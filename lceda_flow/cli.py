"""Unified CLI for lceda-native-flow (100% Native JLCEDA Pro, zero KiCad)."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from .agent_loop import run_agent_loop
from .audit import run_four_way_audit, save_audit_markdown
from .bom_view import generate_bom_split_report
from .lcsc_gate import run_stock_and_param_gate
from .pcb import (
    apply_routes_pours_and_silk,
    cold_start_verify,
    export_manufacturing_artifacts,
    run_routing_for_spec,
    save_route_snapshot,
    sync_place_and_extract_pads,
)
from .schematic import build_native_schematic, locate_eprj3_path
from .session import LcedaSession, bootstrap_empty_eprj3
from .spec import load_spec, validate_spec
from .ui_report import generate_acceptance_report_html


def _print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _print_summary(kind: str, data: dict[str, Any]) -> None:
    ok_lbl = "PASS" if data.get("ok") else "FAIL"
    if kind == "doctor":
        print(f"[{ok_lbl}] lceda-pro doctor | version={data.get('version', 'unknown')} | binary={data.get('binary', '-')}")
        if data.get("error"):
            print(f"  error: {data['error']}")
    elif kind == "preflight":
        spec_all = data.get("spec_issues") or []
        gate_all = (data.get("lcsc_gate") or {}).get("issues") or []
        spec_errs = [i for i in spec_all if i.get("severity") == "error"]
        spec_warns = [i for i in spec_all if i.get("severity") != "error"]
        gate_errs = [i for i in gate_all if i.get("severity") == "error"]
        gate_warns = [i for i in gate_all if i.get("severity") != "error"]
        print(
            f"[{ok_lbl}] preflight {data.get('project_name')} | "
            f"spec_errors={len(spec_errs)} (warnings={len(spec_warns)}) | "
            f"lcsc_errors={len(gate_errs)} (warnings={len(gate_warns)})"
        )
        for it in spec_errs + gate_errs:
            print(f"  - [ERROR:{it.get('code')}] {it.get('message')}")
        for it in spec_warns + gate_warns:
            print(f"  - [WARN:{it.get('code')}] {it.get('message')}")
    elif kind in ("build", "patch"):
        rt = ((data.get("pcb") or {}).get("route")) or {}
        cs = data.get("cold_start") or {}
        print(
            f"[{ok_lbl}] {kind} {data.get('project_name')} | elapsed={data.get('elapsed_s', '-')}s | "
            f"frozen={rt.get('kept_frozen_segments', 0)} ({float(rt.get('frozen_segment_ratio') or 0.0) * 100:.1f}%) | "
            f"new_segs={rt.get('new_segments', 0)} | drc=({cs.get('sch_errors', '-')}/{cs.get('pcb_errors', '-')})"
        )
    elif kind == "audit":
        gb = data.get("gerber") or {}
        bm = data.get("bom") or {}
        print(
            f"[{ok_lbl}] audit {data.get('project_name')} | drills={gb.get('total_drills', 0)} | "
            f"keepout_hits={len(gb.get('keepout_hits') or [])} | bom_rows={bm.get('rows', 0)} | "
            f"foreign_zips={len(data.get('foreign_gerber_zips') or [])}"
        )
    elif kind == "report":
        print(
            f"[{ok_lbl}] report written -> {data.get('out')} "
            f"({data.get('bytes', 0):,} bytes, {data.get('passed', 0)}/{data.get('cases', 0)} passed)"
        )
    elif kind == "bom-split":
        t = data.get("totals") or {}
        print(
            f"[{ok_lbl}] bom-split -> {data.get('out')} | mode={data.get('source_mode')} | "
            f"buy={t.get('buy_lines', 0)}种/{t.get('buy_qty', 0)}颗 (≈¥{t.get('buy_board_cny', 0):.2f}/板) | "
            f"owned={t.get('owned_lines', 0)}种/{t.get('owned_qty', 0)}颗 | "
            f"in_stock={t.get('in_stock', 0)}/{t.get('lcsc_checked', 0)}"
        )
    else:
        _print_json(data)


def cmd_doctor(args: argparse.Namespace) -> int:
    try:
        sess = LcedaSession(binary=args.lceda_bin)
        ver = sess.version_header()
        doc = sess.doctor()
        res = {"ok": True, "version": ver, "binary": sess.binary, "doctor": doc}
        _print_summary("doctor", res) if args.summary else _print_json(res)
        return 0
    except Exception as e:
        res = {"ok": False, "error": str(e)}
        _print_summary("doctor", res) if args.summary else _print_json(res)
        return 1


def cmd_preflight(args: argparse.Namespace) -> int:
    spec = load_spec(args.spec)
    spec_issues = validate_spec(spec)
    spec_errs = [i for i in spec_issues if i["severity"] == "error"]
    gate = run_stock_and_param_gate(
        spec,
        cache_path=args.cache,
        offline=args.offline,
        save_cache_path=args.save_cache,
    )
    ok = (not spec_errs) and gate["ok"]
    res = {
        "ok": ok,
        "project_name": spec.get("project_name"),
        "spec_issues": spec_issues,
        "lcsc_gate": gate,
    }
    _print_summary("preflight", res) if args.summary else _print_json(res)
    return 0 if ok else 2


def _run_build_pipeline(
    spec: dict[str, Any],
    out_dir: Path,
    lceda_bin: str | None = None,
    cache_path: str | None = None,
    offline: bool = False,
    snapshot_path: Path | None = None,
    reroute_nets: set[str] | None = None,
    skip_cold_start: bool = False,
) -> tuple[bool, dict[str, Any]]:
    t0 = time.time()
    out_dir.mkdir(parents=True, exist_ok=True)
    in_snap = snapshot_path if (snapshot_path is not None and reroute_nets is not None) else None
    out_snap = out_dir / "route_snapshot.json"

    # 1. Pre-design deterministic gates
    spec_issues = validate_spec(spec)
    if any(i["severity"] == "error" for i in spec_issues):
        return False, {"ok": False, "stage": "spec_validate", "spec_issues": spec_issues}

    gate = run_stock_and_param_gate(spec, cache_path=cache_path, offline=offline)
    if not gate["ok"]:
        return False, {"ok": False, "stage": "lcsc_gate", "lcsc_gate": gate}

    # 2. Bootstrap clean native .eprj3 on disk (works without login!) & open headlessly
    eprj3_dir = out_dir / spec["project_name"]
    eprj3_path = bootstrap_empty_eprj3(
        eprj3_dir,
        spec["project_name"],
        description=spec.get("description", "Generated by lceda-native-flow"),
    )

    sess = LcedaSession(binary=lceda_bin)
    try:
        sess.open_headless(project_path=eprj3_path)
        sch_res = build_native_schematic(sess, spec)
        if sch_res.get("wireErrors"):
            return False, {"ok": False, "stage": "schematic_wire", "schematic": sch_res}

        sync_res = sync_place_and_extract_pads(sess, spec)
        extracted_pads = sync_res.get("pads") or []

        route_res = run_routing_for_spec(
            spec,
            extracted_pads,
            snapshot_path=in_snap,
            reroute_nets=reroute_nets,
        )
        segs = route_res.pop("segments")
        vias = route_res.pop("vias")
        if not route_res["ok"]:
            return False, {"ok": False, "stage": "routing", "route": route_res}

        apply_res = apply_routes_pours_and_silk(sess, spec, segs, vias)
        save_route_snapshot(out_snap, segs, vias)

        saved_files = export_manufacturing_artifacts(sess, spec["project_name"], out_dir)
        link_path = out_dir / f"{spec['project_name']}.eprj3"
        if link_path.is_symlink() or link_path.exists():
            link_path.unlink()
        try:
            rel_target = os.path.relpath(eprj3_path.resolve(), out_dir.resolve())
            link_path.symlink_to(rel_target)
        except OSError:
            pass
    finally:
        sess.stop()

    # 3. Cold-start strict DRC verification
    cold_res = None
    if eprj3_path and not skip_cold_start:
        cold_res = cold_start_verify(eprj3_path, binary=lceda_bin)

    # 4. Four-in-one manufacturing audit
    audit = run_four_way_audit(
        spec,
        out_dir,
        drc_report=cold_res,
        cache_path=cache_path,
        offline=offline,
    )
    save_audit_markdown(audit, out_dir / "ACCEPTANCE_REPORT.md")

    report = {
        "ok": bool(audit["ok"] and sch_res.get("schDrcCount") == 0 and route_res["ok"]),
        "elapsed_s": round(time.time() - t0, 2),
        "project_name": spec["project_name"],
        "eprj3_path": str(eprj3_path) if eprj3_path else None,
        "schematic": {
            "placed": sch_res.get("placedCount"),
            "wired_pins": sch_res.get("wiredPins"),
            "nc_pins": sch_res.get("ncPins"),
            "sch_drc_count": sch_res.get("schDrcCount"),
            "sch_drc_bool": sch_res.get("schDrcBool"),
            "sch_drc_sample": sch_res.get("schDrcItems", [])[:10],
        },
        "pcb": {
            "comps": sync_res.get("compCount"),
            "extracted_pads": len(extracted_pads),
            "route": route_res,
            "apply": apply_res,
        },
        "cold_start": cold_res,
        "artifacts": saved_files,
        "audit": audit,
    }
    return report["ok"], report


def cmd_build(args: argparse.Namespace) -> int:
    spec = load_spec(args.spec)
    ok, report = _run_build_pipeline(
        spec,
        Path(args.out),
        lceda_bin=args.lceda_bin,
        cache_path=args.cache,
        offline=args.offline,
        skip_cold_start=args.skip_cold_start,
    )
    _print_summary("build", report) if args.summary else _print_json(report)
    return 0 if ok else 1


def cmd_patch(args: argparse.Namespace) -> int:
    spec = load_spec(args.spec)
    nets = {n.strip() for n in args.reroute_nets.split(",") if n.strip()}
    ok, report = _run_build_pipeline(
        spec,
        Path(args.out),
        lceda_bin=args.lceda_bin,
        cache_path=args.cache,
        offline=args.offline,
        snapshot_path=Path(args.snapshot),
        reroute_nets=nets,
        skip_cold_start=args.skip_cold_start,
    )
    _print_summary("patch", report) if args.summary else _print_json(report)
    return 0 if ok else 1


def cmd_audit(args: argparse.Namespace) -> int:
    spec = load_spec(args.spec)
    drc = json.loads(Path(args.drc_json).read_text(encoding="utf-8")) if args.drc_json else None
    audit = run_four_way_audit(
        spec,
        args.project_dir,
        drc_report=drc,
        cache_path=args.cache,
        offline=args.offline,
    )
    if args.report:
        save_audit_markdown(audit, args.report)
    _print_summary("audit", audit) if args.summary else _print_json(audit)
    return 0 if audit["ok"] else 1


def cmd_report(args: argparse.Namespace) -> int:
    res = generate_acceptance_report_html(
        args.summary_json,
        args.out,
        title=args.title,
    )
    _print_summary("report", res) if args.summary else _print_json(res)
    return 0 if res["ok"] else 1


def cmd_bom_split(args: argparse.Namespace) -> int:
    spec = load_spec(args.spec)
    offboard = [x for x in (args.offboard or []) if x.strip()]
    res = generate_bom_split_report(
        spec,
        args.out,
        inventory_path=args.inventory,
        cache_path=args.cache,
        offline=args.offline,
        title=args.title,
        guide_3d_href=args.guide_3d,
        pcb_img_href=args.pcb_img,
        offboard_notes=offboard or None,
        include_buy_links=args.buy_links,
    )
    out_obj = {k: v for k, v in res.items() if k != "split"}
    _print_summary("bom-split", out_obj) if args.summary else _print_json(out_obj)
    return 0 if res["ok"] else 1


def cmd_agent(args: argparse.Namespace) -> int:
    seed = load_spec(args.seed_spec) if args.seed_spec else None
    res = run_agent_loop(
        prompt=args.prompt,
        out_spec_path=args.out_spec,
        seed_spec=seed,
        max_rounds=args.max_rounds,
        offline=args.offline,
        cache_path=args.cache,
        model=args.model,
        base_url=args.base_url,
    )
    _print_json(res)
    if res["ok"] and args.build_out:
        spec = load_spec(res["spec_path"])
        ok, report = _run_build_pipeline(
            spec,
            Path(args.build_out),
            lceda_bin=args.lceda_bin,
            cache_path=args.cache,
            offline=args.offline,
        )
        _print_json(report)
        return 0 if ok else 1
    return 0 if res["ok"] else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="lceda-flow",
        description="100% 嘉立创原生闭环画板工作流（零 KiCad 依赖，基于 lceda-pro CLI 与 .eprj3）",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    s_doc = sub.add_parser("doctor", help="检查本机 lceda-pro 客户端与连接状态")
    s_doc.add_argument("--lceda-bin", default=None)
    s_doc.add_argument("--summary", action="store_true", help="输出简洁人类可读摘要（默认输出 JSON）")
    s_doc.set_defaults(func=cmd_doctor)

    s_pre = sub.add_parser("preflight", help="前置门禁：校验 board_spec.json、电气规则、立创实时库存与参数")
    s_pre.add_argument("spec")
    s_pre.add_argument("--cache", default=None)
    s_pre.add_argument("--save-cache", default=None)
    s_pre.add_argument("--offline", action="store_true")
    s_pre.add_argument("--summary", action="store_true", help="输出简洁人类可读摘要（默认输出 JSON）")
    s_pre.set_defaults(func=cmd_preflight)

    s_bld = sub.add_parser("build", help="全流程原生构建 .eprj3 -> 协商布线 -> 覆铜 -> 冷启动 DRC -> 导出与四联检")
    s_bld.add_argument("spec")
    s_bld.add_argument("--out", required=True)
    s_bld.add_argument("--lceda-bin", default=None)
    s_bld.add_argument("--cache", default=None)
    s_bld.add_argument("--offline", action="store_true")
    s_bld.add_argument("--skip-cold-start", action="store_true")
    s_bld.add_argument("--summary", action="store_true", help="输出简洁人类可读摘要（默认输出 JSON）")
    s_bld.set_defaults(func=cmd_build)

    s_pat = sub.add_parser("patch", help="微创增量改板：冻结未受影响走线，仅协商重布指定网络")
    s_pat.add_argument("spec")
    s_pat.add_argument("--snapshot", required=True)
    s_pat.add_argument("--reroute-nets", required=True, help="逗号分隔的网络名，如 LED_A,LED_B")
    s_pat.add_argument("--out", required=True)
    s_pat.add_argument("--lceda-bin", default=None)
    s_pat.add_argument("--cache", default=None)
    s_pat.add_argument("--offline", action="store_true")
    s_pat.add_argument("--skip-cold-start", action="store_true")
    s_pat.add_argument("--summary", action="store_true", help="输出简洁人类可读摘要（默认输出 JSON）")
    s_pat.set_defaults(func=cmd_patch)

    s_aud = sub.add_parser("audit", help="纯离线/在线四联检：Gerber/.DRL 禁孔区/BOM 测试点与库存/DRC 汇总")
    s_aud.add_argument("spec")
    s_aud.add_argument("--project-dir", required=True)
    s_aud.add_argument("--drc-json", default=None)
    s_aud.add_argument("--cache", default=None)
    s_aud.add_argument("--offline", action="store_true")
    s_aud.add_argument("--report", default=None)
    s_aud.add_argument("--summary", action="store_true", help="输出简洁人类可读摘要（默认输出 JSON）")
    s_aud.set_defaults(func=cmd_audit)

    s_rep = sub.add_parser("report", help="生成离线单文件交互式 HTML 验收报告（零外链依赖）")
    s_rep.add_argument("--summary-json", required=True, help="SUMMARY.json、build report 或 audit JSON 路径")
    s_rep.add_argument("--out", required=True, help="输出 HTML 文件路径，如 out/report.html")
    s_rep.add_argument("--title", default="lceda-native-flow Acceptance Report")
    s_rep.add_argument("--summary", action="store_true", help="输出简洁人类可读摘要（默认输出 JSON）")
    s_rep.set_defaults(func=cmd_report)

    s_bom = sub.add_parser("bom-split", help="生成库存复用 vs 需采购双栏 BOM 对照 HTML（零外链依赖）")
    s_bom.add_argument("spec")
    s_bom.add_argument("--inventory", default=None, help="本地元件盒 inventory.json（支持列表或字典格式）")
    s_bom.add_argument("--cache", default=None, help="立创库存快照缓存 JSON")
    s_bom.add_argument("--offline", action="store_true", help="仅用快照缓存，不联网查询")
    s_bom.add_argument("--out", required=True, help="输出 HTML 路径，如 docs/case4_eco_bom_split.html")
    s_bom.add_argument("--title", default=None)
    s_bom.add_argument("--guide-3d", default=None, help="可选：板外辅料 3D 图解网页相对链接")
    s_bom.add_argument("--pcb-img", default=None, help="可选：原生 PCB 渲染图相对链接")
    s_bom.add_argument("--offboard", action="append", default=[], help="可选：板外辅料说明（支持 '描述|淘宝搜索词|DIY提示' 格式，可重复传入）")
    s_bom.add_argument("--buy-links", action="store_true", help="可选：为需采购件及板外辅料生成官方淘宝搜索页超链接（s.taobao.com/search?q=...，禁编造单品 ID）")
    s_bom.add_argument("--summary", action="store_true", help="输出简洁人类可读摘要（默认输出 JSON）")
    s_bom.set_defaults(func=cmd_bom_split)

    s_agt = sub.add_parser("agent", help="大模型闭环：自然语言 -> board_spec.json -> 门禁自修复 -> 可选一键构建")
    s_agt.add_argument("--prompt", required=True)
    s_agt.add_argument("--out-spec", required=True)
    s_agt.add_argument("--seed-spec", default=None)
    s_agt.add_argument("--max-rounds", type=int, default=3)
    s_agt.add_argument("--model", default=None)
    s_agt.add_argument("--base-url", default=None)
    s_agt.add_argument("--build-out", default=None)
    s_agt.add_argument("--lceda-bin", default=None)
    s_agt.add_argument("--cache", default=None)
    s_agt.add_argument("--offline", action="store_true")
    s_agt.set_defaults(func=cmd_agent)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
