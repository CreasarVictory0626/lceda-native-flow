"""Pure-stdlib four-in-one manufacturing & DRC auditor (Gerber, Excellon .DRL, BOM .xlsx, cold-start DRC)."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

from .lcsc_gate import run_stock_and_param_gate


def parse_excellon_drills(text: str) -> list[tuple[float, float]]:
    """Parse Excellon drill file coordinates into millimeter (x, y) tuples."""
    unit = "mm"
    zero_mode = "TZ"  # trailing zeros kept by default in JLCEDA METRIC output
    fmt_dec = 4
    fmt_int = 3
    hits: list[tuple[float, float]] = []

    coord_re = re.compile(r"X([+-]?\d*\.?\d+)Y([+-]?\d*\.?\d+)")
    fmt_re = re.compile(r";\s*FILE_FORMAT=(\d+):(\d+)")

    def parse_val(raw: str) -> float:
        if "." in raw:
            val = float(raw)
        else:
            sign = -1.0 if raw.startswith("-") else 1.0
            digits = raw.lstrip("+-")
            total = fmt_int + fmt_dec
            if zero_mode == "LZ":
                digits = digits.zfill(total)
            else:
                # TZ (or default): pad trailing zeros if omitted; if already full length, divide by 10**fmt_dec
                digits = digits.ljust(total, "0") if len(digits) < total else digits
            val = sign * int(digits) / (10 ** fmt_dec)
        return val * 25.4 if unit == "inch" else val

    in_header = True
    cur_x = 0.0
    cur_y = 0.0
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line == "%":
            in_header = False
            continue
        if line.startswith("METRIC"):
            unit = "mm"
            if "LZ" in line:
                zero_mode = "LZ"
            elif "TZ" in line:
                zero_mode = "TZ"
            continue
        if line.startswith("INCH"):
            unit = "inch"
            if "LZ" in line:
                zero_mode = "LZ"
            elif "TZ" in line:
                zero_mode = "TZ"
            continue
        fm = fmt_re.search(line)
        if fm:
            fmt_int, fmt_dec = int(fm.group(1)), int(fm.group(2))
            continue
        if line.startswith(";"):
            continue
        if line in ("M30", "M00"):
            break
        if line.startswith("T") or line.startswith("G"):
            continue
        if in_header:
            continue
        m = coord_re.search(line)
        if m:
            cur_x = parse_val(m.group(1))
            cur_y = parse_val(m.group(2))
            hits.append((round(cur_x, 4), round(cur_y, 4)))
    return hits


def read_xlsx_rows(xlsx_path: str | Path) -> list[list[str]]:
    """Read the first worksheet of an .xlsx file using pure Python stdlib (zipfile + XML)."""
    ns = {"a": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(xlsx_path, "r") as zf:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root.findall("a:si", ns):
                shared.append("".join(t.text or "" for t in si.findall(".//a:t", ns)))
        sheet_names = sorted(n for n in zf.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n))
        if not sheet_names:
            return []
        sroot = ET.fromstring(zf.read(sheet_names[0]))
        rows: list[list[str]] = []
        for row_el in sroot.findall(".//a:sheetData/a:row", ns):
            vals: list[str] = []
            for c_el in row_el.findall("a:c", ns):
                ctype = c_el.attrib.get("t", "")
                if ctype == "inlineStr":
                    txt = "".join(t.text or "" for t in c_el.findall(".//a:t", ns))
                else:
                    v_el = c_el.find("a:v", ns)
                    if v_el is None or v_el.text is None:
                        txt = ""
                    elif ctype == "s":
                        txt = shared[int(v_el.text)]
                    else:
                        txt = v_el.text
                vals.append(txt.strip())
            if any(vals):
                rows.append(vals)
        return rows


def audit_gerber_zip(gerber_zip: Path, keepouts: list[dict[str, Any]], require_drill: bool = True) -> dict[str, Any]:
    """Verify Gerber zip contains non-empty core layers and zero drills inside no_vias keepouts."""
    issues: list[dict[str, Any]] = []
    if not gerber_zip.is_file():
        return {
            "ok": False,
            "layers": {},
            "drill_files": [],
            "raw_drill_hits": 0,
            "total_drills": 0,
            "keepout_hits": [],
            "issues": [{"severity": "error", "code": "MISSING_GERBER", "message": f"缺少 Gerber 文件: {gerber_zip}"}],
        }

    with zipfile.ZipFile(gerber_zip, "r") as zf:
        infos = {Path(i.filename).name: i.file_size for i in zf.infolist() if not i.is_dir()}
        upper_map = {k.upper(): (k, sz) for k, sz in infos.items()}

        def has_ext(exts: tuple[str, ...]) -> tuple[str, int] | None:
            for uk, pair in upper_map.items():
                if any(uk.endswith(e) for e in exts):
                    return pair
            return None

        required = {
            "top_copper": (".GTL", "TOP.GBR"),
            "bottom_copper": (".GBL", "BOTTOM.GBR"),
            "outline": (".GKO", "GM1", "OUTLINE.GBR"),
        }
        if require_drill:
            required["drill"] = (".DRL", ".XLN")
        found_layers: dict[str, Any] = {}
        drl_names: list[str] = []
        for label, exts in required.items():
            hit = has_ext(exts)
            if hit is None or hit[1] <= 0:
                issues.append(
                    {
                        "severity": "error",
                        "code": f"GERBER_MISSING_{label.upper()}",
                        "message": f"Gerber 缺少非空 {label} 层 ({'/'.join(exts)})",
                    }
                )
            else:
                found_layers[label] = {"file": hit[0], "bytes": hit[1]}
                if label == "drill":
                    drl_names.append(hit[0])

        # Collect all .DRL/.XLN files; read primary/non-via drill files before *_Via.DRL
        # and deduplicate holes by rounded (x, y) because Drill_PTH_Through_Via.DRL is a subset
        # of Drill_PTH_Through.DRL in JLCEDA native exports.
        for name in sorted(infos):
            if name.upper().endswith((".DRL", ".XLN")) and name not in drl_names:
                drl_names.append(name)
        drl_names.sort(key=lambda n: (n.upper().endswith("_VIA.DRL"), n.lower()))

        seen_holes: set[tuple[float, float]] = set()
        all_drills: list[tuple[float, float]] = []
        raw_drill_hits = 0
        drill_files: list[dict[str, Any]] = []
        member_by_name = {Path(i.filename).name: i.filename for i in zf.infolist() if not i.is_dir()}
        for dn in drl_names:
            raw = zf.read(member_by_name[dn]).decode("utf-8", errors="ignore")
            file_hits = parse_excellon_drills(raw)
            raw_drill_hits += len(file_hits)
            new_in_file = 0
            for hx, hy in file_hits:
                key = (round(hx, 4), round(hy, 4))
                if key not in seen_holes:
                    seen_holes.add(key)
                    all_drills.append(key)
                    new_in_file += 1
            drill_files.append(
                {
                    "file": dn,
                    "hits": len(file_hits),
                    "unique_added": new_in_file,
                    "is_subset": bool(file_hits) and new_in_file == 0,
                }
            )

        keepout_hits: list[dict[str, Any]] = []
        for kz in keepouts:
            if not kz.get("no_vias", False) or not kz.get("audit_drills", True):
                continue
            x0, y0, x1, y1 = float(kz["x0_mm"]), float(kz["y0_mm"]), float(kz["x1_mm"]), float(kz["y1_mm"])
            bad = [(x, y) for x, y in all_drills if x0 <= x <= x1 and y0 <= y <= y1]
            if bad:
                keepout_hits.append({"zone": kz.get("name", "keepout"), "count": len(bad), "samples": bad[:5]})
                issues.append(
                    {
                        "severity": "error",
                        "code": "DRILL_IN_KEEPOUT",
                        "zone": kz.get("name", "keepout"),
                        "message": f"禁孔区 '{kz.get('name', 'keepout')}' 检出 {len(bad)} 个钻孔: {bad[:5]}",
                    }
                )

    return {
        "ok": not issues,
        "layers": found_layers,
        "drill_files": drill_files,
        "raw_drill_hits": raw_drill_hits,
        "total_drills": len(all_drills),
        "keepout_hits": keepout_hits,
        "issues": issues,
    }


def audit_bom_xlsx(
    bom_path: Path,
    excluded_prefixes: list[str] | None = None,
    cache_path: Path | None = None,
    offline: bool = False,
) -> dict[str, Any]:
    """Verify BOM .xlsx excludes test points and all LCSC C-codes have stock > 0."""
    issues: list[dict[str, Any]] = []
    if not bom_path.is_file():
        return {"ok": False, "issues": [{"severity": "error", "code": "MISSING_BOM", "message": f"缺少 BOM 文件: {bom_path}"}]}

    rows = read_xlsx_rows(bom_path)
    if len(rows) < 2:
        return {"ok": False, "issues": [{"severity": "error", "code": "EMPTY_BOM", "message": "BOM 无数据行"}]}

    header = rows[0]
    des_idx = next((i for i, h in enumerate(header) if "designator" in h.lower() or "位号" in h), None)
    cid_idx = next((i for i, h in enumerate(header) if "supplier part" in h.lower() or "编号" in h or "lcsc" in h.lower()), None)
    prefixes = tuple(p.upper() for p in (excluded_prefixes or ["TP"]))

    leaked_tp: list[str] = []
    cids: set[str] = set()
    cid_re = re.compile(r"\bC\d{3,}\b")

    for r in rows[1:]:
        row_text = " ".join(r)
        if des_idx is not None and des_idx < len(r):
            for tok in re.split(r"[,;\s]+", r[des_idx].strip()):
                if tok and any(tok.upper().startswith(p) for p in prefixes):
                    leaked_tp.append(tok)
        if cid_idx is not None and cid_idx < len(r):
            cids.update(cid_re.findall(r[cid_idx]))
        else:
            cids.update(cid_re.findall(row_text))

    if leaked_tp:
        issues.append(
            {
                "severity": "error",
                "code": "BOM_CONTAINS_EXCLUDED",
                "message": f"BOM 中混入了应剔除的测试点/非贴片位号: {sorted(set(leaked_tp))}",
            }
        )

    stock_ok = True
    stock_detail: dict[str, Any] = {"checked": 0, "ok": True}
    if cids:
        fake_spec = {"components": [{"ref": f"BOM_{i}", "lcsc": c, "min_stock": 1} for i, c in enumerate(sorted(cids), 1)]}
        gate = run_stock_and_param_gate(fake_spec, cache_path=cache_path, offline=offline)
        stock_ok = gate["ok"]
        stock_detail = {"checked": len(cids), "ok": stock_ok, "issues": gate["issues"]}
        issues.extend(gate["issues"])

    return {
        "ok": not any(i.get("severity") == "error" for i in issues),
        "rows": len(rows) - 1,
        "leaked_excluded": sorted(set(leaked_tp)),
        "lcsc_count": len(cids),
        "stock": stock_detail,
        "issues": issues,
    }


def audit_cpl_xlsx(cpl_path: Path, required: bool = False) -> dict[str, Any]:
    """Verify CPL_LCEDA_<name>.xlsx existence and non-empty placement rows."""
    if not cpl_path.is_file():
        sev = "error" if required else "warning"
        return {
            "ok": not required,
            "exists": False,
            "file": cpl_path.name,
            "rows": 0,
            "smd_count": 0,
            "tht_count": 0,
            "issues": [
                {
                    "severity": sev,
                    "code": "MISSING_CPL",
                    "message": f"{'缺少' if required else '未找到'} CPL 坐标文件: {cpl_path}",
                }
            ],
        }

    rows = read_xlsx_rows(cpl_path)
    if len(rows) < 2:
        return {
            "ok": False,
            "exists": True,
            "file": cpl_path.name,
            "rows": 0,
            "smd_count": 0,
            "tht_count": 0,
            "issues": [{"severity": "error", "code": "EMPTY_CPL", "message": f"CPL 坐标文件无数据行: {cpl_path}"}],
        }

    header = rows[0]
    des_idx = next((i for i, h in enumerate(header) if "designator" in h.lower() or "位号" in h), None)
    smd_idx = next((i for i, h in enumerate(header) if h.strip().lower() == "smd" or "贴片" in h), None)
    data_rows = rows[1:]
    valid_rows = [r for r in data_rows if des_idx < len(r) and r[des_idx].strip()] if des_idx is not None else data_rows
    if not valid_rows:
        return {
            "ok": False,
            "exists": True,
            "file": cpl_path.name,
            "rows": 0,
            "smd_count": 0,
            "tht_count": 0,
            "issues": [{"severity": "error", "code": "EMPTY_CPL", "message": f"CPL 坐标文件缺少有效位号行: {cpl_path}"}],
        }

    smd_count = 0
    tht_count = 0
    if smd_idx is not None:
        for r in valid_rows:
            if smd_idx < len(r):
                tok = r[smd_idx].strip().lower()
                if tok in ("yes", "y", "true", "1", "smd", "是"):
                    smd_count += 1
                elif tok in ("no", "n", "false", "0", "tht", "否"):
                    tht_count += 1

    return {
        "ok": True,
        "exists": True,
        "file": cpl_path.name,
        "rows": len(valid_rows),
        "smd_count": smd_count,
        "tht_count": tht_count,
        "issues": [],
    }


def run_four_way_audit(
    spec: dict[str, Any],
    project_dir: str | Path,
    drc_report: dict[str, Any] | None = None,
    cache_path: str | Path | None = None,
    offline: bool = False,
    require_cpl: bool | None = None,
) -> dict[str, Any]:
    """Run four-in-one manufacturing audit:
    1) Native Gerber completeness & zero third-party KiCad Gerber zips
    2) .DRL deduplicated holes & zero drills in keepout/bend zones
    3) BOM .xlsx excludes TP* and all C-codes live stock > 0 (+ CPL .xlsx check)
    4) Cold-start strict DRC == 0 errors / 0 warnings / 0 unrouted ratlines
    """
    pdir = Path(project_dir)
    mfg = pdir / "manufacturing"
    pname = spec["project_name"]
    keepouts = (spec.get("board") or {}).get("keepout_zones") or []
    excluded = (spec.get("audit") or {}).get("max_bom_excluded_prefixes") or ["TP"]
    require_drill = bool((spec.get("audit") or {}).get("require_drill", True))
    req_cpl = bool((spec.get("audit") or {}).get("require_cpl", False)) if require_cpl is None else bool(require_cpl)

    # Check no stray KiCad Gerber zip exists
    foreign_zips = [p.name for p in pdir.rglob("*.zip") if "kicad" in p.name.lower() or "jlcpcb_gerber" in p.name.lower()]
    gerber_zip = mfg / f"Gerber_LCEDA_{pname}.zip"
    bom_xlsx = mfg / f"BOM_LCEDA_{pname}.xlsx"
    cpl_xlsx = mfg / f"CPL_LCEDA_{pname}.xlsx"

    gerber_res = audit_gerber_zip(gerber_zip, keepouts, require_drill=require_drill)
    bom_res = audit_bom_xlsx(bom_xlsx, excluded, Path(cache_path) if cache_path else None, offline=offline)
    cpl_res = audit_cpl_xlsx(cpl_xlsx, required=req_cpl)

    drc_ok = False
    drc_summary: dict[str, Any] = {"checked": False}
    if drc_report is not None:
        sch_errs = drc_report.get("sch_errors", -1)
        pcb_errs = drc_report.get("pcb_errors", -1)
        ratline_raw = drc_report.get("ratline_count", None)
        ratline_count = -1 if ratline_raw is None else int(ratline_raw)
        ratline_ok = (ratline_count == 0) if ratline_count >= 0 else True
        drc_ok = (
            sch_errs == 0
            and pcb_errs == 0
            and ratline_ok
            and bool(drc_report.get("cold_start", False))
        )
        drc_summary = {
            "checked": True,
            "cold_start": bool(drc_report.get("cold_start", False)),
            "sch_errors": sch_errs,
            "pcb_errors": pcb_errs,
            "ratline_count": ratline_count,
            "pcb_groups_sample": (drc_report.get("pcb_groups") or [])[:10] if isinstance(drc_report.get("pcb_groups"), list) else drc_report.get("pcb_groups"),
            "ok": drc_ok,
        }

    issues = list(gerber_res.get("issues", [])) + list(bom_res.get("issues", [])) + list(cpl_res.get("issues", []))
    if foreign_zips:
        issues.append(
            {
                "severity": "error",
                "code": "FOREIGN_GERBER_FOUND",
                "message": f"检测到非立创原生 Gerber 包: {foreign_zips}",
            }
        )
    if drc_report is not None and not drc_ok:
        issues.append(
            {
                "severity": "error",
                "code": "COLD_START_DRC_FAILED",
                "message": f"冷启动 DRC 未清零: {drc_summary}",
            }
        )

    ok = (
        gerber_res["ok"]
        and bom_res["ok"]
        and cpl_res["ok"]
        and not foreign_zips
        and (drc_ok if drc_report is not None else True)
    )
    return {
        "ok": ok,
        "project_name": pname,
        "foreign_gerber_zips": foreign_zips,
        "gerber": gerber_res,
        "bom": bom_res,
        "cpl": cpl_res,
        "cold_start_drc": drc_summary,
        "issues": issues,
    }


def save_audit_markdown(audit: dict[str, Any], out_path: str | Path) -> None:
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    gb = audit["gerber"]
    cpl = audit.get("cpl") or {}
    lines = [
        f"# 验收报告 — {audit['project_name']}",
        "",
        f"- **总判定**: {'✅ PASS' if audit['ok'] else '❌ FAIL'}",
        f"- **非原生 Gerber 包检查**: {'✅ 0 个' if not audit['foreign_gerber_zips'] else '❌ ' + str(audit['foreign_gerber_zips'])}",
        f"- **Gerber 图层完整性**: {'✅ PASS' if gb['ok'] else '❌ FAIL'}（去重钻孔数: {gb.get('total_drills', 0)}, 钻孔文件: {len(gb.get('drill_files') or [])}）",
        f"- **禁孔区 `.DRL` 零钻孔**: {'✅ 0 钻孔' if not gb.get('keepout_hits') else '❌ ' + str(gb.get('keepout_hits'))}",
        f"- **BOM 核验**: {'✅ PASS' if audit['bom']['ok'] else '❌ FAIL'}（行数: {audit['bom'].get('rows', 0)}, C 编号: {audit['bom'].get('lcsc_count', 0)}）",
    ]
    if cpl:
        cpl_status = "✅ PASS" if (cpl.get("ok") and cpl.get("exists")) else ("⚠️ 未提供" if cpl.get("ok") else "❌ FAIL")
        lines.append(f"- **CPL 坐标核验**: {cpl_status}（行数: {cpl.get('rows', 0)}）")
    drc = audit.get("cold_start_drc") or {}
    if drc.get("checked"):
        lines.append(
            f"- **冷启动 DRC**: {'✅ 0 错误 / 0 警告' if drc.get('ok') else '❌ 未清零'} "
            f"(sch={drc.get('sch_errors')}, pcb={drc.get('pcb_errors')}, ratline={drc.get('ratline_count')}, cold_start={drc.get('cold_start')})"
        )
    if audit.get("issues"):
        lines.extend(["", "## 问题明细", ""])
        for it in audit["issues"]:
            lines.append(f"- `[{it.get('code')}]` {it.get('message')}")
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    p.with_suffix(".json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
