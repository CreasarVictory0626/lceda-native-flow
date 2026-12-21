"""Split a board_spec.json BOM into Owned/Reuse vs To-Buy vs Excluded pads.

Supports both:
- list-of-dicts inventory format (e.g. [{"lcsc": "C602037", "box": "4-4", "have": "∞", "name": "22uF", "pkg": "C0805"}])
- dict inventory format (e.g. {"C602037": {"box": "4-4", "have": "∞"}} or {"C602037": "4-4"})

Generates an offline, zero-CDN interactive HTML BOM workbench with live/cached
LCSC stock verification, MOQ pricing estimate, and copyable buy list.
"""

from __future__ import annotations

import concurrent.futures
import html
import json
import re
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .lcsc_gate import fetch_lcsc_detail

DEFAULT_USD_TO_CNY = 7.2
_BOX_ROLE_RE = re.compile(r"\[盒\s*([A-Za-z0-9\-]+)\]")


def taobao_search_url(query: str) -> str:
    """Build a deterministic Taobao search URL (never fabricate item IDs)."""
    q = (query or "").strip()
    return "https://s.taobao.com/search?q=" + urllib.parse.quote(q)


def load_inventory_map(path: str | Path | None) -> dict[str, dict[str, Any]]:
    """Load an optional local component-box inventory JSON keyed by uppercase LCSC C-code."""
    if not path:
        return {}
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Inventory file not found: {p}")
    raw = json.loads(p.read_text(encoding="utf-8"))
    inv: dict[str, dict[str, Any]] = {}
    if isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            cid = str(item.get("lcsc") or "").strip().upper()
            if not cid:
                continue
            inv[cid] = {
                "lcsc": cid,
                "box": str(item.get("box") or "").strip(),
                "have": str(item.get("have") if item.get("have") is not None else "有"),
                "name": str(item.get("name") or ""),
                "pkg": str(item.get("pkg") or ""),
                "src": str(item.get("src") or ""),
            }
    elif isinstance(raw, dict):
        for k, v in raw.items():
            cid = str(k).strip().upper()
            if not cid:
                continue
            if isinstance(v, dict):
                inv[cid] = {
                    "lcsc": cid,
                    "box": str(v.get("box") or "").strip(),
                    "have": str(v.get("have") if v.get("have") is not None else v.get("qty", "有")),
                    "name": str(v.get("name") or ""),
                    "pkg": str(v.get("pkg") or ""),
                    "src": str(v.get("src") or ""),
                }
            else:
                inv[cid] = {"lcsc": cid, "box": str(v).strip(), "have": "有", "name": "", "pkg": "", "src": ""}
    else:
        raise ValueError("Unsupported inventory JSON format: expected list or dict")
    return inv


def _extract_box_from_role(role: str) -> str:
    m = _BOX_ROLE_RE.search(role or "")
    return m.group(1) if m else ""


def _resolve_lcsc_details(
    cids: list[str],
    cache_path: str | Path | None = None,
    offline: bool = True,
    max_workers: int = 8,
) -> dict[str, dict[str, Any]]:
    details: dict[str, dict[str, Any]] = {}
    if cache_path and Path(cache_path).is_file():
        raw = json.loads(Path(cache_path).read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            for k, v in raw.items():
                if isinstance(v, dict):
                    details[str(k).strip().upper()] = v
    if offline:
        return details

    to_fetch = [c for c in sorted(set(cids)) if c]
    if not to_fetch:
        return details
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(max_workers, len(to_fetch))) as ex:
        futs = {ex.submit(fetch_lcsc_detail, cid): cid for cid in to_fetch}
        for fut in concurrent.futures.as_completed(futs):
            cid = futs[fut]
            try:
                details[cid] = fut.result()
            except Exception as exc:
                details.setdefault(cid, {"lcsc": cid, "error": str(exc)})
    return details


def split_bom_by_inventory(
    spec: dict[str, Any],
    inventory: dict[str, dict[str, Any]] | None = None,
    lcsc_details: dict[str, dict[str, Any]] | None = None,
    usd_to_cny: float = DEFAULT_USD_TO_CNY,
) -> dict[str, Any]:
    """Group components by LCSC code and split into owned/reuse, to_buy, and excluded."""
    inv = inventory or {}
    det_map = lcsc_details or {}
    grouped: dict[str, dict[str, Any]] = {}

    for comp in spec.get("components") or []:
        cid = str(comp.get("lcsc") or "").strip().upper()
        ref = str(comp.get("ref") or "")
        role = str(comp.get("role") or "")
        in_bom = comp.get("bom", True) is not False
        bucket_key = f"{'BOM' if in_bom else 'EXCL'}:{cid}:{ref if not cid else ''}"
        if not in_bom:
            bucket_key = f"EXCL:{cid}"
        else:
            bucket_key = f"BOM:{cid}"

        entry = grouped.get(bucket_key)
        if entry is None:
            det = det_map.get(cid) or {}
            inv_item = inv.get(cid)
            role_box = _extract_box_from_role(role)
            entry = {
                "lcsc": cid,
                "in_bom": in_bom,
                "refs": [],
                "qty": 0,
                "roles": [],
                "expected_value": str(comp.get("expected_value") or ""),
                "model": str(det.get("model") or ""),
                "package": str(det.get("package") or (inv_item or {}).get("pkg") or ""),
                "brand": str(det.get("brand") or ""),
                "stock": det.get("stock"),
                "moq": det.get("moq"),
                "unit_price_usd": det.get("unit_price_usd"),
                "min_stock": int(comp.get("min_stock") or 0),
                "box": str((inv_item or {}).get("box") or role_box),
                "have": str((inv_item or {}).get("have") or ""),
                "owned": bool(in_bom and (inv_item is not None)),
            }
            grouped[bucket_key] = entry
        entry["refs"].append(ref)
        entry["qty"] += 1
        if role and role not in entry["roles"]:
            entry["roles"].append(role)
        if entry["in_bom"] and not entry["box"]:
            entry["box"] = _extract_box_from_role(role)

    owned_rows: list[dict[str, Any]] = []
    buy_rows: list[dict[str, Any]] = []
    excluded_rows: list[dict[str, Any]] = []

    for e in grouped.values():
        stock = e["stock"]
        if isinstance(stock, int):
            if stock <= 0:
                e["stock_status"] = "oos"
            elif stock < max(e["min_stock"], e["qty"] * 5, 10):
                e["stock_status"] = "low"
            else:
                e["stock_status"] = "ok"
        else:
            e["stock_status"] = "unknown"

        up = e["unit_price_usd"]
        moq = e["moq"] or e["qty"]
        buy_qty = max(int(e["qty"]), int(moq))
        if isinstance(up, (int, float)):
            e["board_cost_usd"] = round(float(up) * int(e["qty"]), 4)
            e["moq_cost_usd"] = round(float(up) * buy_qty, 4)
            e["board_cost_cny"] = round(e["board_cost_usd"] * usd_to_cny, 2)
            e["moq_cost_cny"] = round(e["moq_cost_usd"] * usd_to_cny, 2)
            e["buy_qty"] = buy_qty
        else:
            e["board_cost_usd"] = None
            e["moq_cost_usd"] = None
            e["board_cost_cny"] = None
            e["moq_cost_cny"] = None
            e["buy_qty"] = buy_qty

        e["summary_role"] = e["roles"][0] if e["roles"] else ""
        if not e["in_bom"]:
            excluded_rows.append(e)
        elif e["owned"]:
            owned_rows.append(e)
        else:
            buy_rows.append(e)

    owned_rows.sort(key=lambda r: (r["box"], r["refs"][0] if r["refs"] else ""))
    buy_rows.sort(key=lambda r: r["refs"][0] if r["refs"] else r["lcsc"])
    excluded_rows.sort(key=lambda r: r["refs"][0] if r["refs"] else r["lcsc"])

    buy_board_usd = round(sum(float(r["board_cost_usd"]) for r in buy_rows if r["board_cost_usd"] is not None), 4)
    buy_moq_usd = round(sum(float(r["moq_cost_usd"]) for r in buy_rows if r["moq_cost_usd"] is not None), 4)
    all_bom_rows = owned_rows + buy_rows
    in_stock_count = sum(1 for r in all_bom_rows if r["stock_status"] in ("ok", "low"))
    oos_count = sum(1 for r in all_bom_rows if r["stock_status"] == "oos")

    return {
        "project_name": str(spec.get("project_name") or "project"),
        "description": str(spec.get("description") or ""),
        "board": spec.get("board") or {},
        "usd_to_cny": usd_to_cny,
        "owned": owned_rows,
        "to_buy": buy_rows,
        "excluded": excluded_rows,
        "totals": {
            "owned_lines": len(owned_rows),
            "owned_qty": sum(r["qty"] for r in owned_rows),
            "buy_lines": len(buy_rows),
            "buy_qty": sum(r["qty"] for r in buy_rows),
            "excluded_lines": len(excluded_rows),
            "excluded_qty": sum(r["qty"] for r in excluded_rows),
            "buy_board_usd": buy_board_usd,
            "buy_moq_usd": buy_moq_usd,
            "buy_board_cny": round(buy_board_usd * usd_to_cny, 2),
            "buy_moq_cny": round(buy_moq_usd * usd_to_cny, 2),
            "lcsc_checked": len(all_bom_rows),
            "in_stock": in_stock_count,
            "out_of_stock": oos_count,
        },
    }


def _stock_badge(row: dict[str, Any]) -> str:
    st = row["stock_status"]
    stock = row.get("stock")
    if st == "ok":
        return f'<span class="stk stk-ok">现货 {stock:,}</span>'
    if st == "low":
        return f'<span class="stk stk-low">偏低 {stock:,}</span>'
    if st == "oos":
        return '<span class="stk stk-oos">缺货 0</span>'
    return '<span class="stk stk-unk">待查询</span>'


def render_bom_split_html(
    split_data: dict[str, Any],
    *,
    title: str | None = None,
    guide_3d_href: str | None = None,
    pcb_img_href: str | None = None,
    source_mode: str = "cache",
    offboard_notes: list[str] | None = None,
    include_buy_links: bool = False,
) -> str:
    """Render a zero-CDN, single-file interactive BOM split HTML page."""
    proj = str(split_data.get("project_name") or "project")
    page_title = title or f"{proj} · 库存复用 vs 需采购 BOM 对照清单"
    totals = split_data["totals"]
    gen_ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    bd = split_data.get("board") or {}
    board_dim = f"{bd.get('width_mm', '?')} × {bd.get('height_mm', '?')} mm" if bd else "-"
    mode_lbl = "实时接口核验 (wmsc.lcsc.com)" if source_mode == "live" else "快照缓存核验 (offline)"

    def row_html(r: dict[str, Any], kind: str) -> str:
        refs = html.escape(", ".join(r["refs"]))
        cid = html.escape(r["lcsc"])
        model = html.escape(r.get("model") or "-")
        pkg = html.escape(r.get("package") or "-")
        role = html.escape(r.get("summary_role") or "")
        moq_s = str(r.get("moq")) if r.get("moq") is not None else "-"
        if kind == "buy":
            if r.get("board_cost_cny") is not None:
                price_cell = (
                    f"<div class='mono'>${r['unit_price_usd']:.4f} / 颗</div>"
                    f"<div class='muted'>单板 ≈¥{r['board_cost_cny']:.2f} · MOQ({r['buy_qty']}) ≈¥{r['moq_cost_cny']:.2f}</div>"
                )
            else:
                price_cell = "<span class='muted'>以立创结算页为准</span>"
            if include_buy_links:
                q_parts = [r.get("model") or r["lcsc"], r.get("package") or ""]
                tb_url = html.escape(taobao_search_url(" ".join(x for x in q_parts if x)))
                price_cell += f"<div><a class='tb-link' href='{tb_url}' target='_blank' rel='noopener noreferrer'>淘宝搜散买 ↗</a></div>"
            extra = f"<td class='num mono'>{r['qty']}</td><td class='num mono'>{moq_s}</td><td>{price_cell}</td>"
        elif kind == "owned":
            box = html.escape(r.get("box") or "已有库存")
            have = html.escape(r.get("have") or "有")
            extra = (
                f"<td class='num mono'>{r['qty']}</td>"
                f"<td><span class='box-pill'>盒 {box}</span> <span class='muted'>存:{have}</span></td>"
                f"<td class='ok-text mono'>¥0 复用</td>"
            )
        else:
            extra = f"<td class='num mono'>{r['qty']}</td><td colspan='2' class='muted'><code>bom:false</code> 仅焊孔/测点，无需采购</td>"
        search_txt = html.escape(f"{refs} {cid} {model} {pkg} {r.get('box','')} {role}".lower())
        return (
            f"<tr data-search='{search_txt}'>"
            f"<td class='mono'><b>{refs}</b></td>"
            f"<td><code class='cid'>{cid}</code></td>"
            f"<td><div class='m-name'>{model}</div><div class='role-sub'>{role}</div></td>"
            f"<td class='mono'>{pkg}</td>"
            f"<td>{_stock_badge(r)}</td>"
            f"{extra}"
            f"</tr>"
        )

    buy_trs = "".join(row_html(r, "buy") for r in split_data["to_buy"]) or '<tr><td colspan="8" class="muted empty">全部 BOM 器件均命中本地库存，无需额外下单！</td></tr>'
    own_trs = "".join(row_html(r, "owned") for r in split_data["owned"]) or '<tr><td colspan="8" class="muted empty">未匹配到已有盒装库存（传入 <code>--inventory</code> 可自动识别）。</td></tr>'
    exc_trs = "".join(row_html(r, "excl") for r in split_data["excluded"])

    buy_copy_lines = [
        f"{r['lcsc']}\t{r['model']}\t单板x{r['qty']}\tMOQ={r.get('moq') or '-'}\t库存={r.get('stock')}\t位号={','.join(r['refs'])}"
        for r in split_data["to_buy"]
    ]
    copy_payload = html.escape("\n".join(buy_copy_lines) if buy_copy_lines else "全部复用已有库存，无必买 BOM")

    offboard_html = ""
    if offboard_notes:
        items_li: list[str] = []
        for raw_note in offboard_notes:
            # Support optional "label|taobao_query|diy_tip" pipe syntax, or plain text note
            parts = [s.strip() for s in str(raw_note).split("|")]
            if len(parts) >= 2 and include_buy_links and parts[1]:
                lbl = html.escape(parts[0])
                tb_q = parts[1]
                tb_url = html.escape(taobao_search_url(tb_q))
                diy = f" <span class='muted'>· DIY：{html.escape(parts[2])}</span>" if len(parts) >= 3 and parts[2] else ""
                items_li.append(
                    f"<li>{lbl} <a class='tb-link' href='{tb_url}' target='_blank' rel='noopener noreferrer'>淘宝搜「{html.escape(tb_q)}」↗</a>{diy}</li>"
                )
            else:
                items_li.append(f"<li>{html.escape(' · '.join(p for p in parts if p))}</li>")
        offboard_html = (
            '<section class="card"><h2>三、板外辅料 / 线材与 DIY 替代提示（现成有就不用买）</h2>'
            f'<ul class="off-list">{"".join(items_li)}</ul>'
            + ('<div class="note">链接均为官方搜索页（<code>s.taobao.com/search?q=</code>），不编造易失效的单品 ID；打开前无需外部脚本加载，页面本身仍可完全离线浏览。</div>' if include_buy_links else '')
            + '</section>'
        )

    links_html = ""
    link_btns = []
    if guide_3d_href:
        link_btns.append(f'<a class="nav-cta primary" href="{html.escape(guide_3d_href)}">打开交互式 3D 装配图解 ↗</a>')
    if pcb_img_href:
        link_btns.append(f'<a class="nav-cta" href="{html.escape(pcb_img_href)}">查看原生 PCB 图 ↗</a>')
    if link_btns:
        links_html = f'<div class="cta-row">{"".join(link_btns)}</div>'

    return f"""<!DOCTYPE html>
<html lang="zh-CN" data-theme="dark">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>{html.escape(page_title)}</title>
<style>
:root {{
  --bg: #080d1a; --panel: #101827; --panel-2: #131f35; --ink: #e2e8f0;
  --muted: #94a3b8; --border: rgba(148,163,184,0.18); --emerald: #10b981;
  --amber: #f59e0b; --red: #ef4444; --blue: #38bdf8;
}}
html[data-theme="light"] {{
  --bg: #f4f6fa; --panel: #ffffff; --panel-2: #f8fafc; --ink: #0f172a;
  --muted: #475569; --border: #cbd5e1;
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0; padding: 24px 20px 56px; background: var(--bg); color: var(--ink);
  font-family: "Microsoft YaHei", "PingFang SC", Arial, sans-serif; line-height: 1.55;
}}
.wrap {{ max-width: 1280px; margin: 0 auto; }}
header {{
  display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-end;
  gap: 14px; padding-bottom: 16px; border-bottom: 1px solid var(--border); margin-bottom: 18px;
}}
.eyebrow {{
  display: inline-block; font-size: 11.5px; font-weight: 700; color: var(--emerald);
  background: rgba(16,185,129,0.14); border: 1px solid rgba(16,185,129,0.35);
  padding: 3px 10px; border-radius: 999px; margin-bottom: 8px;
}}
h1 {{ margin: 0 0 4px; font-size: clamp(21px, 2.5vw, 28px); }}
.sub {{ margin: 0; color: var(--muted); font-size: 13.5px; }}
.cta-row {{ display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }}
.nav-cta, button.btn {{
  display: inline-flex; align-items: center; gap: 6px; padding: 7px 13px; border-radius: 8px;
  font-size: 12.5px; font-weight: 600; text-decoration: none; cursor: pointer; font-family: inherit;
  background: var(--panel); color: var(--ink); border: 1px solid var(--border);
}}
.nav-cta.primary, button.btn.primary {{ background: var(--emerald); color: #052e16; border-color: var(--emerald); }}
.kpis {{
  display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr)); gap: 12px; margin-bottom: 18px;
}}
.kpi {{
  background: var(--panel); border: 1px solid var(--border); border-radius: 12px; padding: 13px 15px;
}}
.kpi .lbl {{ font-size: 11.5px; color: var(--muted); }}
.kpi .val {{ font-size: 22px; font-weight: 700; margin-top: 2px; }}
.kpi .hint {{ font-size: 11px; color: var(--muted); margin-top: 2px; }}
.ok-text {{ color: var(--emerald); }} .amber-text {{ color: var(--amber); }} .red-text {{ color: var(--red); }}
.toolbar {{
  display: flex; flex-wrap: wrap; gap: 10px; justify-content: space-between; align-items: center; margin-bottom: 14px;
}}
input.search {{
  min-width: 260px; flex: 1; max-width: 420px; padding: 7px 12px; border-radius: 8px;
  border: 1px solid var(--border); background: var(--panel); color: var(--ink); font-size: 13px;
}}
section.card {{
  background: var(--panel); border: 1px solid var(--border); border-radius: 14px;
  padding: 16px 18px; margin-bottom: 16px; overflow-x: auto;
}}
section.card.buy-card {{ border-color: rgba(245,158,11,0.45); }}
section.card.own-card {{ border-color: rgba(16,185,129,0.40); }}
section.card h2 {{
  margin: 0 0 10px; font-size: 16px; display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px;
}}
table {{ width: 100%; border-collapse: collapse; font-size: 12.6px; }}
th, td {{ padding: 9px 10px; border-bottom: 1px solid var(--border); text-align: left; vertical-align: top; }}
th {{ font-size: 11.5px; color: var(--muted); background: var(--panel-2); white-space: nowrap; }}
tr:last-child td {{ border-bottom: none; }}
.num {{ text-align: right; }} .mono {{ font-family: "JetBrains Mono", Consolas, monospace; font-size: 12px; }}
code.cid {{ background: rgba(56,189,248,0.12); color: var(--blue); padding: 2px 6px; border-radius: 5px; font-family: Consolas, monospace; }}
.m-name {{ font-weight: 600; }}
.role-sub {{ font-size: 11.5px; color: var(--muted); margin-top: 2px; }}
.stk {{ display: inline-block; padding: 2px 7px; border-radius: 999px; font-size: 11px; font-weight: 700; white-space: nowrap; }}
.stk-ok {{ background: rgba(16,185,129,0.16); color: #34d399; }}
.stk-low {{ background: rgba(245,158,11,0.18); color: #fbbf24; }}
.stk-oos {{ background: rgba(239,68,68,0.18); color: #f87171; }}
.stk-unk {{ background: rgba(148,163,184,0.16); color: var(--muted); }}
.box-pill {{ display: inline-block; background: rgba(16,185,129,0.14); color: #34d399; border: 1px solid rgba(16,185,129,0.35); padding: 2px 7px; border-radius: 6px; font-size: 11.5px; font-weight: 700; }}
.tb-link {{ display: inline-block; margin-top: 3px; font-size: 11.2px; font-weight: 600; color: #fb923c; text-decoration: none; border: 1px solid rgba(251,146,60,0.4); padding: 1px 6px; border-radius: 5px; background: rgba(251,146,60,0.1); }}
.tb-link:hover {{ background: rgba(251,146,60,0.22); }}
.muted {{ color: var(--muted); font-size: 11.5px; }}
.empty {{ text-align: center; padding: 18px; }}
.off-list {{ margin: 0; padding-left: 20px; font-size: 13px; }}
.off-list li {{ margin-bottom: 5px; }}
.note {{
  font-size: 12px; color: var(--muted); background: var(--panel-2); border: 1px solid var(--border);
  border-radius: 10px; padding: 10px 14px; margin-top: 10px;
}}
footer {{ text-align: center; color: var(--muted); font-size: 11.5px; margin-top: 18px; }}
.hidden {{ display: none !important; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <div class="eyebrow">lceda-native-flow · 双栏 BOM 盘点与实时现货核验</div>
      <h1>{html.escape(page_title)}</h1>
      <p class="sub">工程 <code>{html.escape(proj)}</code>（{html.escape(board_dim)}）· {html.escape(mode_lbl)} · 生成于 {gen_ts}</p>
    </div>
    <div class="cta-row">
      {links_html}
      <button class="btn" id="btnTheme" type="button">深/浅色</button>
    </div>
  </header>

  <section class="kpis">
    <div class="kpi"><div class="lbl">需独立采购（种 / 颗）</div><div class="val amber-text">{totals['buy_lines']} 种 / {totals['buy_qty']} 颗</div><div class="hint">单板 ≈¥{totals['buy_board_cny']:.2f} · MOQ 全买 ≈¥{totals['buy_moq_cny']:.2f}</div></div>
    <div class="kpi"><div class="lbl">已有库存复用（¥0）</div><div class="val ok-text">{totals['owned_lines']} 种 / {totals['owned_qty']} 颗</div><div class="hint">命中本地元件盒直接取用</div></div>
    <div class="kpi"><div class="lbl">立创实时有货率</div><div class="val {'ok-text' if totals['out_of_stock'] == 0 else 'red-text'}">{totals['in_stock']} / {totals['lcsc_checked']}</div><div class="hint">缺货 {totals['out_of_stock']} 种</div></div>
    <div class="kpi"><div class="lbl">免买焊孔 / 测试点</div><div class="val">{totals['excluded_lines']} 组 / {totals['excluded_qty']} 处</div><div class="hint">标记 <code>bom:false</code> 不入采购单</div></div>
  </section>

  <div class="toolbar">
    <input class="search" id="searchBox" type="search" placeholder="筛选位号、C编号、型号或盒位（如 C2566 / 4-4）..."/>
    <div class="cta-row">
      <button class="btn primary" id="btnCopyBuy" type="button">复制需采购清单</button>
    </div>
  </div>

  <section class="card buy-card">
    <h2><span>一、需独立采购 BOM（立创商城 / 淘宝散买）</span><span class="amber-text mono">合计 {totals['buy_lines']} 种</span></h2>
    <table>
      <thead><tr><th>位号</th><th>立创编号</th><th>型号 / 作用</th><th>封装</th><th>立创现货</th><th class="num">单板用量</th><th class="num">MOQ</th><th>参考价（国际站×{split_data['usd_to_cny']}）</th></tr></thead>
      <tbody>{buy_trs}</tbody>
    </table>
    <div class="note">提示：<code>wmsc.lcsc.com</code> 为立创国际站公开详情接口，国内 <code>szlcsc.com</code> 现货与最小起订量（MOQ）偶有微差，下单前请以结算页为准；少量实验推荐先看是否可在淘宝散买或用同规格现货平替。</div>
  </section>

  <section class="card own-card">
    <h2><span>二、已有库存复用 BOM（直接从桌面元件盒拿，¥0）</span><span class="ok-text mono">合计 {totals['owned_lines']} 种 / {totals['owned_qty']} 颗</span></h2>
    <table>
      <thead><tr><th>位号</th><th>立创编号</th><th>型号 / 作用</th><th>封装</th><th>立创参考库存</th><th class="num">单板用量</th><th>元件盒位置</th><th>采购成本</th></tr></thead>
      <tbody>{own_trs}</tbody>
    </table>
  </section>

  {f'<section class="card"><h2><span>免买焊孔 / 测试点（不入 BOM）</span><span class="muted mono">{totals["excluded_qty"]} 处</span></h2><table><thead><tr><th>位号</th><th>参考封装 C 编号</th><th>型号 / 作用</th><th>封装</th><th>参考库存</th><th class="num">数量</th><th colspan="2">说明</th></tr></thead><tbody>{exc_trs}</tbody></table></section>' if exc_trs else ''}

  {offboard_html}

  <footer>由 <code>lceda_flow.bom_view</code>（纯 Python 标准库，零外部 CDN）离线生成 · 直接双击 <code>file://</code> 可用</footer>
</div>
<pre id="buyPayload" class="hidden">{copy_payload}</pre>
<script>
(() => {{
  const rows = Array.from(document.querySelectorAll('tbody tr[data-search]'));
  const sb = document.getElementById('searchBox');
  sb.addEventListener('input', () => {{
    const q = (sb.value || '').trim().toLowerCase();
    rows.forEach(tr => tr.classList.toggle('hidden', q && !(tr.dataset.search || '').includes(q)));
  }});
  document.getElementById('btnTheme').addEventListener('click', () => {{
    const r = document.documentElement;
    r.setAttribute('data-theme', r.getAttribute('data-theme') === 'light' ? 'dark' : 'light');
  }});
  const btn = document.getElementById('btnCopyBuy');
  btn.addEventListener('click', async () => {{
    const txt = document.getElementById('buyPayload').textContent;
    try {{
      await navigator.clipboard.writeText(txt);
      btn.textContent = '已复制 ✓';
    }} catch (_) {{
      btn.textContent = '复制失败';
    }}
    setTimeout(() => btn.textContent = '复制需采购清单', 1500);
  }});
}})();
</script>
</body>
</html>
"""


def generate_bom_split_report(
    spec: dict[str, Any],
    out_path: str | Path,
    *,
    inventory_path: str | Path | None = None,
    cache_path: str | Path | None = None,
    offline: bool = False,
    title: str | None = None,
    guide_3d_href: str | None = None,
    pcb_img_href: str | None = None,
    offboard_notes: list[str] | None = None,
    include_buy_links: bool = False,
    usd_to_cny: float = DEFAULT_USD_TO_CNY,
) -> dict[str, Any]:
    inv = load_inventory_map(inventory_path)
    cids = [str(c.get("lcsc") or "").strip().upper() for c in spec.get("components") or []]
    details = _resolve_lcsc_details(cids, cache_path=cache_path, offline=offline)
    split_data = split_bom_by_inventory(spec, inventory=inv, lcsc_details=details, usd_to_cny=usd_to_cny)
    source_mode = "cache" if offline else "live"
    html_text = render_bom_split_html(
        split_data,
        title=title,
        guide_3d_href=guide_3d_href,
        pcb_img_href=pcb_img_href,
        source_mode=source_mode,
        offboard_notes=offboard_notes,
        include_buy_links=include_buy_links,
    )
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html_text, encoding="utf-8")
    return {
        "ok": True,
        "out": str(out),
        "bytes": len(html_text.encode("utf-8")),
        "source_mode": source_mode,
        "totals": split_data["totals"],
        "split": split_data,
    }
