"""Unified CLI for lceda-native-flow (100% Native JLCEDA Pro, zero KiCad)."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from .agent_loop import run_agent_loop
from .audit import run_four_way_audit, save_audit_markdown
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
from .session import LcedaSession
from .spec import load_spec, validate_spec


def _print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def cmd_doctor(args: argparse.Namespace) -> int:
    try:
        sess = LcedaSession(binary=args.lceda_bin)
        ver = sess.version_header()
        doc = sess.doctor()
        _print_json({"ok": True, "version": ver, "binary": sess.binary, "doctor": doc})
        return 0
    except Exception as e:
        _print_json({"ok": False, "error": str(e)})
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
    _print_json(res)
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
    snap = snapshot_path or (out_dir / "route_snapshot.json")

    # 1. Pre-design deterministic gates
    spec_issues = validate_spec(spec)
    if any(i["severity"] == "error" for i in spec_issues):
        return False, {"ok": False, "stage": "spec_validate", "spec_issues": spec_issues}

    gate = run_stock_and_param_gate(spec, cache_path=cache_path, offline=offline)
    if not gate["ok"]:
        return False, {"ok": False, "stage": "lcsc_gate", "lcsc_gate": gate}

    # 2. Headless native JLCEDA schematic + PCB + pad extraction + routing + export
    sess = LcedaSession(binary=lceda_bin)
    try:
        sess.open_headless()
        sch_res = build_native_schematic(sess, spec)
        if sch_res.get("wireErrors"):
            return False, {"ok": False, "stage": "schematic_wire", "schematic": sch_res}

        sync_res = sync_place_and_extract_pads(sess, spec)
        extracted_pads = sync_res.get("pads") or []

        route_res = run_routing_for_spec(
            spec,
            extracted_pads,
            snapshot_path=snap if reroute_nets is not None else None,
            reroute_nets=reroute_nets,
        )
        segs = route_res.pop("segments")
        vias = route_res.pop("vias")
        if not route_res["ok"]:
            return False, {"ok": False, "stage": "routing", "route": route_res}

        apply_res = apply_routes_pours_and_silk(sess, spec, segs, vias)
        save_route_snapshot(snap, segs, vias)

        saved_files = export_manufacturing_artifacts(sess, spec["project_name"], out_dir)
        eprj3_path = locate_eprj3_path(sch_res.get("projectName", spec["project_name"]), sch_res.get("projectPath", ""))
        if eprj3_path:
            link_path = out_dir / f"{spec['project_name']}.eprj3"
            if link_path.is_symlink() or link_path.exists():
                link_path.unlink()
            try:
                link_path.symlink_to(eprj3_path)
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
    _print_json(report)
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
    _print_json(report)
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
    _print_json(audit)
    return 0 if audit["ok"] else 1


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
    s_doc.set_defaults(func=cmd_doctor)

    s_pre = sub.add_parser("preflight", help="前置门禁：校验 board_spec.json、电气规则、立创实时库存与参数")
    s_pre.add_argument("spec")
    s_pre.add_argument("--cache", default=None)
    s_pre.add_argument("--save-cache", default=None)
    s_pre.add_argument("--offline", action="store_true")
    s_pre.set_defaults(func=cmd_preflight)

    s_bld = sub.add_parser("build", help="全流程原生构建 .eprj3 -> 协商布线 -> 覆铜 -> 冷启动 DRC -> 导出与四联检")
    s_bld.add_argument("spec")
    s_bld.add_argument("--out", required=True)
    s_bld.add_argument("--lceda-bin", default=None)
    s_bld.add_argument("--cache", default=None)
    s_bld.add_argument("--offline", action="store_true")
    s_bld.add_argument("--skip-cold-start", action="store_true")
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
    s_pat.set_defaults(func=cmd_patch)

    s_aud = sub.add_parser("audit", help="纯离线/在线四联检：Gerber/.DRL 禁孔区/BOM 测试点与库存/DRC 汇总")
    s_aud.add_argument("spec")
    s_aud.add_argument("--project-dir", required=True)
    s_aud.add_argument("--drc-json", default=None)
    s_aud.add_argument("--cache", default=None)
    s_aud.add_argument("--offline", action="store_true")
    s_aud.add_argument("--report", default=None)
    s_aud.set_defaults(func=cmd_audit)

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
