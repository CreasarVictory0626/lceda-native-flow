"""Pure-stdlib single-file interactive HTML acceptance report generator.

Generates an offline-ready, zero-CDN HTML workbench from either:
- a multi-case SUMMARY.json array (e.g. out/cases/SUMMARY.json),
- a single build report dict, or
- a single four-way audit dict.
"""

from __future__ import annotations

import html
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def load_summary_json(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _portable_path(raw: Any, base_dir: Path | None) -> str:
    if not raw:
        return ""
    s = str(raw)
    p = Path(s)
    if not p.is_absolute():
        return s
    if base_dir is not None:
        try:
            rel = p.resolve().relative_to(base_dir.resolve())
            return rel.as_posix()
        except Exception:
            pass
    # Never leak absolute local home paths into portable reports
    return p.name


def normalize_entries(data: Any, out_dir: Path | None = None) -> list[dict[str, Any]]:
    """Convert SUMMARY.json list or single build/audit dict into normalized case records."""
    raw_items: list[dict[str, Any]]
    if isinstance(data, list):
        raw_items = [x for x in data if isinstance(x, dict)]
    elif isinstance(data, dict):
        if "report" in data or "codes" in data:
            raw_items = [data]
        elif "audit" in data or "schematic" in data or "pcb" in data:
            raw_items = [{"case": data.get("project_name", "build"), "ok": bool(data.get("ok")), "report": data}]
        else:
            raw_items = [
                {
                    "case": data.get("project_name", "audit"),
                    "ok": bool(data.get("ok")),
                    "report": {
                        "ok": bool(data.get("ok")),
                        "project_name": data.get("project_name", "audit"),
                        "audit": data,
                    },
                }
            ]
    else:
        raise ValueError("Unsupported summary JSON structure: expected list or dict")

    entries: list[dict[str, Any]] = []
    for item in raw_items:
        cid = str(item.get("case") or item.get("project_name") or "case")
        ok = bool(item.get("ok"))
        rep = item.get("report") if isinstance(item.get("report"), dict) else None
        codes = [str(c) for c in (item.get("codes") or [])]

        if rep is None and codes:
            entries.append(
                {
                    "id": cid,
                    "project_name": str(item.get("project_name") or cid),
                    "kind": "intercept",
                    "status": "intercepted" if ok else "failed",
                    "ok": ok,
                    "elapsed_s": None,
                    "sch": None,
                    "route": None,
                    "apply": None,
                    "cold_start": None,
                    "gerber": None,
                    "bom": None,
                    "foreign_zips": [],
                    "artifacts": {},
                    "codes": codes,
                    "issues": [],
                }
            )
            continue

        rep = rep or {}
        audit = rep.get("audit") if isinstance(rep.get("audit"), dict) else {}
        sch = rep.get("schematic") if isinstance(rep.get("schematic"), dict) else {}
        pcb = rep.get("pcb") if isinstance(rep.get("pcb"), dict) else {}
        route = pcb.get("route") if isinstance(pcb.get("route"), dict) else {}
        apply_info = pcb.get("apply") if isinstance(pcb.get("apply"), dict) else {}
        cold = rep.get("cold_start") if isinstance(rep.get("cold_start"), dict) else {}
        gerber = audit.get("gerber") if isinstance(audit.get("gerber"), dict) else {}
        bom = audit.get("bom") if isinstance(audit.get("bom"), dict) else {}

        raw_artifacts = rep.get("artifacts") if isinstance(rep.get("artifacts"), dict) else {}
        artifacts = {str(k): _portable_path(v, out_dir) for k, v in raw_artifacts.items()}
        eprj3_rel = _portable_path(rep.get("eprj3_path"), out_dir)
        if eprj3_rel:
            artifacts["eprj3"] = eprj3_rel

        frozen_ratio = float(route.get("frozen_segment_ratio") or 0.0)
        kind = "patch" if frozen_ratio > 0 or int(route.get("kept_frozen_segments") or 0) > 0 else "build"

        entries.append(
            {
                "id": cid,
                "project_name": str(rep.get("project_name") or audit.get("project_name") or cid),
                "kind": kind,
                "status": "passed" if ok else "failed",
                "ok": ok,
                "elapsed_s": rep.get("elapsed_s"),
                "sch": sch,
                "route": route,
                "apply": apply_info,
                "cold_start": cold,
                "gerber": gerber,
                "bom": bom,
                "foreign_zips": list(audit.get("foreign_gerber_zips") or []),
                "artifacts": artifacts,
                "codes": codes,
                "issues": list(audit.get("issues") or []),
            }
        )
    return entries


def _build_metrics_svg(entries: list[dict[str, Any]]) -> str:
    builds = [e for e in entries if e["kind"] in ("build", "patch")]
    if not builds:
        return ""
    w = 960
    row_h = 44
    top_pad = 40
    h = top_pad + len(builds) * row_h + 26
    max_elapsed = max((float(e["elapsed_s"] or 0.0) for e in builds), default=1.0) or 1.0
    max_segs = max(
        (int((e["route"] or {}).get("kept_frozen_segments") or 0) + int((e["route"] or {}).get("new_segments") or 0) for e in builds),
        default=1,
    ) or 1

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" role="img" aria-label="Build and Patch Metrics" style="width:100%;height:auto;display:block;">',
        '<rect width="100%" height="100%" rx="10" fill="var(--panel-alt)"/>',
        '<text x="20" y="24" font-family="Microsoft YaHei, Arial, sans-serif" font-size="13" font-weight="700" fill="var(--ink)">Build Time (s)</text>',
        '<text x="480" y="24" font-family="Microsoft YaHei, Arial, sans-serif" font-size="13" font-weight="700" fill="var(--ink)">Router Segments (Frozen vs New)</text>',
    ]
    for idx, e in enumerate(builds):
        y = top_pad + idx * row_h
        lbl = html.escape(e["id"])
        el = float(e["elapsed_s"] or 0.0)
        bw = (el / max_elapsed) * 230.0
        parts.append(f'<text x="20" y="{y + 20}" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="12" fill="var(--ink)">{lbl}</text>')
        parts.append(f'<rect x="195" y="{y + 8}" width="230" height="16" rx="4" fill="var(--track-bg)"/>')
        parts.append(f'<rect x="195" y="{y + 8}" width="{bw:.1f}" height="16" rx="4" fill="#059669"/>')
        parts.append(f'<text x="{202 + bw:.1f}" y="{y + 20}" font-family="ui-monospace, Menlo, monospace" font-size="11" fill="var(--muted)">{el:.1f}s</text>')

        rt = e["route"] or {}
        kept = int(rt.get("kept_frozen_segments") or 0)
        new = int(rt.get("new_segments") or 0)
        kw = (kept / max_segs) * 330.0
        nw = (new / max_segs) * 330.0
        parts.append(f'<rect x="480" y="{y + 8}" width="330" height="16" rx="4" fill="var(--track-bg)"/>')
        if kw > 0:
            parts.append(f'<rect x="480" y="{y + 8}" width="{kw:.1f}" height="16" rx="4" fill="#059669"/>')
        if nw > 0:
            parts.append(f'<rect x="{480 + kw:.1f}" y="{y + 8}" width="{nw:.1f}" height="16" rx="4" fill="#d97706"/>')
        ratio = float(rt.get("frozen_segment_ratio") or 0.0) * 100.0
        tag = f"{kept} frozen + {new} new ({ratio:.1f}%)" if kept else f"{new} new"
        parts.append(f'<text x="818" y="{y + 20}" font-family="ui-monospace, Menlo, monospace" font-size="11" fill="var(--muted)">{html.escape(tag)}</text>')

    ly = h - 10
    parts.append(f'<rect x="480" y="{ly - 9}" width="10" height="10" rx="2" fill="#059669"/>')
    parts.append(f'<text x="495" y="{ly}" font-family="Microsoft YaHei, Arial, sans-serif" font-size="11" fill="var(--muted)">Frozen segments</text>')
    parts.append(f'<rect x="615" y="{ly - 9}" width="10" height="10" rx="2" fill="#d97706"/>')
    parts.append(f'<text x="630" y="{ly}" font-family="Microsoft YaHei, Arial, sans-serif" font-size="11" fill="var(--muted)">Newly routed segments</text>')
    parts.append("</svg>")
    return "".join(parts)


def render_report_html(
    data: Any,
    title: str = "lceda-native-flow Acceptance Report",
    out_dir: Path | None = None,
) -> str:
    entries = normalize_entries(data, out_dir=out_dir)
    total = len(entries)
    passed = sum(1 for e in entries if e["ok"])
    failed = total - passed
    builds = [e for e in entries if e["kind"] in ("build", "patch")]
    drc_total = sum(
        int((e["cold_start"] or {}).get("sch_errors") or 0) + int((e["cold_start"] or {}).get("pcb_errors") or 0)
        for e in builds
        if e["cold_start"]
    )
    ratlines_total = sum(int((e["cold_start"] or {}).get("ratline_count") or 0) for e in builds if e["cold_start"])
    keepout_hits = sum(len((e["gerber"] or {}).get("keepout_hits") or []) for e in builds)
    foreign_zips = sum(len(e["foreign_zips"]) for e in builds)
    max_freeze = max((float((e["route"] or {}).get("frozen_segment_ratio") or 0.0) for e in builds), default=0.0)
    bom_rows = sum(int((e["bom"] or {}).get("rows") or 0) for e in builds)
    gen_ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    metrics_svg = _build_metrics_svg(entries)
    safe_json = json.dumps(entries, ensure_ascii=False).replace("</", "<\\/")

    cards_html: list[str] = []
    for idx, e in enumerate(entries):
        status = e["status"]
        badge_cls = "badge-pass" if status == "passed" else ("badge-amber" if status == "intercepted" else "badge-fail")
        badge_txt = "PASS" if status == "passed" else ("INTERCEPTED" if status == "intercepted" else "FAIL")
        kind_lbl = "PREFLIGHT GATE" if e["kind"] == "intercept" else ("SURGICAL PATCH" if e["kind"] == "patch" else "NATIVE BUILD")

        search_blob = html.escape(
            " ".join([e["id"], e["project_name"], e["kind"], status] + e["codes"] + list((e["route"] or {}).get("routed_nets") or [])).lower()
        )
        if e["kind"] == "intercept":
            code_pills = "".join(f'<span class="code-pill">{html.escape(c)}</span>' for c in e["codes"])
            body_html = f"""
            <div class="detail-grid">
              <div class="panel-box">
                <h4>Deterministic Gate Interception</h4>
                <p class="muted">Rejected pre-layout before touching <code>lceda-pro</code>. Exact intercepted error codes:</p>
                <div class="pill-wrap">{code_pills}</div>
              </div>
            </div>"""
        else:
            sch = e["sch"] or {}
            rt = e["route"] or {}
            cs = e["cold_start"] or {}
            gb = e["gerber"] or {}
            bm = e["bom"] or {}
            layers = gb.get("layers") or {}
            layer_rows = "".join(
                f"<tr><td>{html.escape(str(k))}</td><td><code>{html.escape(str(v.get('file', '')))}</code></td><td class='num'>{int(v.get('bytes') or 0):,} B</td></tr>"
                for k, v in layers.items()
            ) or '<tr><td colspan="3" class="muted">No Gerber layer summary present.</td></tr>'
            routed_nets = ", ".join(rt.get("routed_nets") or []) or "-"
            freeze_pct = float(rt.get("frozen_segment_ratio") or 0.0) * 100.0
            arts = e["artifacts"] or {}
            art_items = "".join(
                f'<li><span class="art-k">{html.escape(k.upper())}</span> <code>{html.escape(str(v))}</code></li>'
                for k, v in arts.items()
            )
            thumb_html = ""
            if arts.get("png"):
                png_src = html.escape(arts["png"])
                thumb_html = (
                    f'<div class="thumb-wrap">'
                    f'<img src="{png_src}" alt="{html.escape(e["project_name"])} PCB" loading="lazy" '
                    f'onerror="this.parentElement.style.display=\'none\'"/>'
                    f'<div class="thumb-cap">Native PCB Capture ({html.escape(Path(arts["png"]).name)})</div>'
                    f'</div>'
                )
            issues_html = ""
            if e["issues"]:
                li = "".join(
                    f"<li><code>{html.escape(str(it.get('code', 'ISSUE')))}</code> {html.escape(str(it.get('message', '')))}</li>"
                    for it in e["issues"]
                )
                issues_html = f'<div class="panel-box issue-box"><h4>Audit Issues</h4><ul>{li}</ul></div>'

            body_html = f"""
            <div class="mini-kpis">
              <div><span class="mk-lbl">Elapsed</span><span class="mk-val">{e['elapsed_s'] if e['elapsed_s'] is not None else '-'} s</span></div>
              <div><span class="mk-lbl">Cold-Start DRC</span><span class="mk-val ok-text">SCH {cs.get('sch_errors', '-')} / PCB {cs.get('pcb_errors', '-')}</span></div>
              <div><span class="mk-lbl">Ratlines</span><span class="mk-val">{cs.get('ratline_count', '-')}</span></div>
              <div><span class="mk-lbl">Router Iter / Conflict</span><span class="mk-val">{rt.get('iterations', '-')} / {rt.get('conflicts', '-')}</span></div>
              <div><span class="mk-lbl">Frozen Segs</span><span class="mk-val">{rt.get('kept_frozen_segments', 0)} ({freeze_pct:.1f}%)</span></div>
              <div><span class="mk-lbl">New Segs / Vias</span><span class="mk-val">{rt.get('new_segments', 0)} / {rt.get('new_vias', 0)}</span></div>
              <div><span class="mk-lbl">DRL Records</span><span class="mk-val">{gb.get('total_drills', 0)} (Keepout {len(gb.get('keepout_hits') or [])})</span></div>
              <div><span class="mk-lbl">BOM Stock OK</span><span class="mk-val">{bm.get('rows', 0)} rows / {bm.get('lcsc_count', 0)} LCSC</span></div>
            </div>
            <div class="detail-grid">
              <div class="panel-box">
                <h4>Schematic &amp; Routing</h4>
                <table class="kv-table">
                  <tr><td>Placed components</td><td class="num">{sch.get('placed', '-')}</td></tr>
                  <tr><td>Wired / NC pins</td><td class="num">{sch.get('wired_pins', '-')} / {sch.get('nc_pins', '-')}</td></tr>
                  <tr><td>Schematic DRC</td><td class="num">{sch.get('sch_drc_count', '-')}</td></tr>
                  <tr><td>Routed nets</td><td><code>{html.escape(routed_nets)}</code></td></tr>
                  <tr><td>Foreign Gerber zips</td><td class="num">{len(e['foreign_zips'])}</td></tr>
                  <tr><td>BOM leaked TP*</td><td class="num">{len(bm.get('leaked_excluded') or [])}</td></tr>
                </table>
              </div>
              <div class="panel-box">
                <h4>Gerber &amp; Drill Layers</h4>
                <table class="kv-table">{layer_rows}</table>
              </div>
              {f'<div class="panel-box"><h4>Native Artifacts</h4><ul class="art-list">{art_items}</ul></div>' if art_items else ''}
              {thumb_html}
              {issues_html}
            </div>"""

        open_attr = " open" if idx < 2 or not e["ok"] else ""
        cards_html.append(f"""
        <details class="case-card" data-status="{status}" data-search="{search_blob}"{open_attr}>
          <summary class="case-head">
            <div class="head-left">
              <span class="badge {badge_cls}">{badge_txt}</span>
              <span class="kind-chip">{kind_lbl}</span>
              <strong class="case-title">{html.escape(e['id'])}</strong>
              <span class="case-sub">{html.escape(e['project_name'])}</span>
            </div>
            <div class="head-right">
              {f'<span class="meta-chip">{e["elapsed_s"]}s</span>' if e['elapsed_s'] is not None else ''}
              {f'<span class="meta-chip">{len(e["codes"])} codes</span>' if e['codes'] else ''}
              <span class="chev">▾</span>
            </div>
          </summary>
          <div class="case-body">{body_html}</div>
        </details>""")

    return f"""<!DOCTYPE html>
<html lang="en" data-theme="light">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>{html.escape(title)}</title>
<style>
:root {{
  --bg: #f8fafc;
  --panel: #ffffff;
  --panel-alt: #f1f5f9;
  --ink: #0f172a;
  --muted: #475569;
  --border: #cbd5e1;
  --header: #0b1220;
  --emerald: #059669;
  --amber: #d97706;
  --red: #dc2626;
  --track-bg: #e2e8f0;
  --code-bg: #eef2f7;
}}
html[data-theme="dark"] {{
  --bg: #0f172a;
  --panel: #1e293b;
  --panel-alt: #162032;
  --ink: #f1f5f9;
  --muted: #94a3b8;
  --border: #334155;
  --header: #060a14;
  --track-bg: #334155;
  --code-bg: #0b1220;
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0;
  font-family: "Microsoft YaHei", -apple-system, BlinkMacSystemFont, "Segoe UI", Arial, sans-serif;
  background: var(--bg);
  color: var(--ink);
  line-height: 1.5;
}}
header {{
  background: var(--header);
  color: #f8fafc;
  padding: 20px 28px;
  border-bottom: 3px solid var(--emerald);
}}
.header-inner {{
  max-width: 1180px;
  margin: 0 auto;
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
}}
header h1 {{ margin: 0; font-size: 21px; letter-spacing: 0.2px; }}
.hdr-sub {{ color: #94a3b8; font-size: 13px; margin-top: 3px; }}
.hdr-actions {{ display: flex; gap: 8px; align-items: center; }}
button.ctrl-btn {{
  background: #1e293b;
  color: #f8fafc;
  border: 1px solid #334155;
  border-radius: 7px;
  padding: 6px 12px;
  font-size: 12px;
  cursor: pointer;
}}
button.ctrl-btn:hover {{ border-color: var(--emerald); }}
main {{ max-width: 1180px; margin: 22px auto 48px; padding: 0 20px; }}
.kpi-strip {{
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(165px, 1fr));
  gap: 12px;
  margin-bottom: 18px;
}}
.kpi {{
  background: var(--panel);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px 16px;
}}
.kpi .k-lbl {{ font-size: 11px; text-transform: uppercase; letter-spacing: 0.6px; color: var(--muted); }}
.kpi .k-val {{ font-size: 22px; font-weight: 700; margin-top: 4px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }}
.ok-text {{ color: var(--emerald); }}
.fail-text {{ color: var(--red); }}
.chart-card {{
  background: var(--panel);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px;
  margin-bottom: 18px;
}}
.toolbar {{
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 14px;
}}
.filter-group {{ display: flex; gap: 6px; flex-wrap: wrap; }}
.filter-btn {{
  border: 1px solid var(--border);
  background: var(--panel);
  color: var(--ink);
  border-radius: 999px;
  padding: 5px 13px;
  font-size: 12px;
  cursor: pointer;
  font-weight: 600;
}}
.filter-btn.active {{ background: var(--emerald); color: #fff; border-color: var(--emerald); }}
input.search-box {{
  border: 1px solid var(--border);
  background: var(--panel);
  color: var(--ink);
  border-radius: 8px;
  padding: 6px 12px;
  font-size: 13px;
  min-width: 220px;
}}
details.case-card {{
  background: var(--panel);
  border: 1px solid var(--border);
  border-radius: 10px;
  margin-bottom: 12px;
  overflow: hidden;
}}
summary.case-head {{
  list-style: none;
  cursor: pointer;
  padding: 13px 16px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}}
summary.case-head::-webkit-details-marker {{ display: none; }}
.head-left, .head-right {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
.badge {{
  font-size: 11px;
  font-weight: 700;
  padding: 3px 9px;
  border-radius: 999px;
  letter-spacing: 0.4px;
}}
.badge-pass {{ background: #d1fae5; color: #065f46; }}
.badge-amber {{ background: #fef3c7; color: #92400e; }}
.badge-fail {{ background: #fee2e2; color: #991b1b; }}
.kind-chip, .meta-chip {{
  font-size: 11px;
  color: var(--muted);
  background: var(--panel-alt);
  border: 1px solid var(--border);
  padding: 2px 8px;
  border-radius: 6px;
  font-family: ui-monospace, Menlo, monospace;
}}
.case-title {{ font-size: 15px; }}
.case-sub {{ color: var(--muted); font-size: 13px; }}
.case-body {{ border-top: 1px solid var(--border); padding: 14px 16px 18px; }}
.mini-kpis {{
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(145px, 1fr));
  gap: 8px;
  margin-bottom: 14px;
}}
.mini-kpis > div {{
  background: var(--panel-alt);
  border-radius: 8px;
  padding: 8px 10px;
  display: flex;
  flex-direction: column;
}}
.mk-lbl {{ font-size: 11px; color: var(--muted); }}
.mk-val {{ font-size: 13px; font-weight: 700; font-family: ui-monospace, Menlo, monospace; }}
.detail-grid {{
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(290px, 1fr));
  gap: 12px;
}}
.panel-box {{
  background: var(--panel-alt);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 12px;
}}
.panel-box h4 {{ margin: 0 0 8px; font-size: 13px; }}
.issue-box {{ border-color: var(--red); }}
.kv-table {{ width: 100%; border-collapse: collapse; font-size: 12px; }}
.kv-table td {{ padding: 4px 0; border-bottom: 1px solid var(--border); }}
.kv-table tr:last-child td {{ border-bottom: none; }}
.num {{ text-align: right; font-family: ui-monospace, Menlo, monospace; }}
code {{
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 11.5px;
  background: var(--code-bg);
  padding: 1px 5px;
  border-radius: 4px;
  word-break: break-all;
}}
.pill-wrap {{ display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }}
.code-pill {{
  background: #fef3c7;
  color: #92400e;
  border: 1px solid #f59e0b;
  font-family: ui-monospace, Menlo, monospace;
  font-size: 12px;
  font-weight: 600;
  padding: 4px 9px;
  border-radius: 6px;
}}
.art-list {{ list-style: none; padding: 0; margin: 0; font-size: 12px; }}
.art-list li {{ margin-bottom: 5px; display: flex; gap: 6px; align-items: baseline; flex-wrap: wrap; }}
.art-k {{ font-weight: 700; color: var(--emerald); min-width: 58px; font-size: 11px; }}
.thumb-wrap {{
  background: #0b1220;
  border-radius: 8px;
  padding: 10px;
  text-align: center;
}}
.thumb-wrap img {{ max-width: 100%; height: auto; border-radius: 4px; }}
.thumb-cap {{ color: #94a3b8; font-size: 11px; margin-top: 6px; }}
.muted {{ color: var(--muted); font-size: 12px; }}
footer {{
  text-align: center;
  color: var(--muted);
  font-size: 12px;
  margin-top: 28px;
}}
.hidden {{ display: none !important; }}
</style>
</head>
<body>
<header>
  <div class="header-inner">
    <div>
      <h1>{html.escape(title)}</h1>
      <div class="hdr-sub">100% Native JLCEDA Pro (.eprj3) · Zero KiCad · Offline Single-File Report · Generated {gen_ts}</div>
    </div>
    <div class="hdr-actions">
      <button class="ctrl-btn" id="btnExpand" type="button">Expand All</button>
      <button class="ctrl-btn" id="btnCopy" type="button">Copy JSON</button>
      <button class="ctrl-btn" id="btnTheme" type="button">Dark / Light</button>
    </div>
  </div>
</header>
<main>
  <section class="kpi-strip">
    <div class="kpi"><div class="k-lbl">Cases Passed</div><div class="k-val {'ok-text' if failed == 0 else 'fail-text'}">{passed} / {total}</div></div>
    <div class="kpi"><div class="k-lbl">Cold-Start DRC Errors</div><div class="k-val {'ok-text' if drc_total == 0 else 'fail-text'}">{drc_total}</div></div>
    <div class="kpi"><div class="k-lbl">Unrouted Ratlines</div><div class="k-val {'ok-text' if ratlines_total == 0 else 'fail-text'}">{ratlines_total}</div></div>
    <div class="kpi"><div class="k-lbl">Keepout Drill Hits</div><div class="k-val {'ok-text' if keepout_hits == 0 else 'fail-text'}">{keepout_hits}</div></div>
    <div class="kpi"><div class="k-lbl">Foreign Gerber Zips</div><div class="k-val {'ok-text' if foreign_zips == 0 else 'fail-text'}">{foreign_zips}</div></div>
    <div class="kpi"><div class="k-lbl">Max Patch Freeze</div><div class="k-val">{max_freeze * 100:.1f}%</div></div>
    <div class="kpi"><div class="k-lbl">BOM Rows Audited</div><div class="k-val">{bom_rows}</div></div>
  </section>
  {f'<section class="chart-card">{metrics_svg}</section>' if metrics_svg else ''}
  <section class="toolbar">
    <div class="filter-group" role="tablist">
      <button class="filter-btn active" data-filter="all" type="button">All ({total})</button>
      <button class="filter-btn" data-filter="passed" type="button">Passed ({sum(1 for e in entries if e['status'] == 'passed')})</button>
      <button class="filter-btn" data-filter="intercepted" type="button">Intercepted ({sum(1 for e in entries if e['status'] == 'intercepted')})</button>
      <button class="filter-btn" data-filter="failed" type="button">Failed ({sum(1 for e in entries if e['status'] == 'failed')})</button>
    </div>
    <input id="searchInput" class="search-box" type="search" placeholder="Filter case, net, or error code..."/>
  </section>
  <section id="casesList">
    {''.join(cards_html)}
  </section>
  <footer>Generated offline by <code>lceda_flow.ui_report</code> (pure Python stdlib, zero external CDN dependencies).</footer>
</main>
<script id="reportData" type="application/json">{safe_json}</script>
<script>
(() => {{
  const cards = Array.from(document.querySelectorAll('details.case-card'));
  const buttons = Array.from(document.querySelectorAll('.filter-btn'));
  const search = document.getElementById('searchInput');
  let activeFilter = 'all';

  function applyFilter() {{
    const q = (search.value || '').trim().toLowerCase();
    for (const c of cards) {{
      const st = c.getAttribute('data-status');
      const hay = c.getAttribute('data-search') || '';
      const okFilter = activeFilter === 'all' || st === activeFilter;
      const okSearch = !q || hay.includes(q);
      c.classList.toggle('hidden', !(okFilter && okSearch));
    }}
  }}
  buttons.forEach(b => b.addEventListener('click', () => {{
    buttons.forEach(x => x.classList.remove('active'));
    b.classList.add('active');
    activeFilter = b.getAttribute('data-filter');
    applyFilter();
  }}));
  search.addEventListener('input', applyFilter);

  const btnExpand = document.getElementById('btnExpand');
  let expanded = false;
  btnExpand.addEventListener('click', () => {{
    expanded = !expanded;
    cards.forEach(c => {{ c.open = expanded; }});
    btnExpand.textContent = expanded ? 'Collapse All' : 'Expand All';
  }});

  document.getElementById('btnTheme').addEventListener('click', () => {{
    const root = document.documentElement;
    root.setAttribute('data-theme', root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark');
  }});

  const btnCopy = document.getElementById('btnCopy');
  btnCopy.addEventListener('click', async () => {{
    const txt = document.getElementById('reportData').textContent;
    try {{
      await navigator.clipboard.writeText(txt);
      btnCopy.textContent = 'Copied!';
    }} catch (e) {{
      btnCopy.textContent = 'Copy unavailable';
    }}
    setTimeout(() => {{ btnCopy.textContent = 'Copy JSON'; }}, 1500);
  }});
}})();
</script>
</body>
</html>
"""


def generate_acceptance_report_html(
    summary_json_path: str | Path,
    out_path: str | Path,
    title: str = "lceda-native-flow Acceptance Report",
) -> dict[str, Any]:
    data = load_summary_json(summary_json_path)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    html_text = render_report_html(data, title=title, out_dir=out.parent)
    out.write_text(html_text, encoding="utf-8")
    entries = normalize_entries(data, out_dir=out.parent)
    return {
        "ok": True,
        "out": str(out),
        "bytes": len(html_text.encode("utf-8")),
        "cases": len(entries),
        "passed": sum(1 for e in entries if e["ok"]),
    }
