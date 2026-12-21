#!/usr/bin/env python3
"""Generate exact 4-layer Archimedean planar Tesla coil spiral specs, SVG preview,
and native JLCEDA Pro (`pcb_PrimitiveLine`) JS snippet for Case 5.

Stackup (65 x 65 mm, 4-layer free OSP coupon compatible):
  - L1 (Top)   : Secondary spiral CCW outer(29.0mm) -> inner(5.5mm), tw=0.127, sp=0.127 (92 turns)
  - L2 (Inner1): Secondary spiral CCW inner(5.5mm)  -> outer(29.0mm) (92 turns)
  - L3 (Inner2): Secondary spiral CCW outer(29.0mm) -> inner(5.5mm)  (92 turns) -> ends at center HV pin!
  - L4 (Bottom): Wide 1.2mm 3-turn printed primary ring at outer edge r=[25.0, 29.8] mm (>12mm clear from HV!)

All 3 secondary layers carry CCW current viewed from +Z so magnetic fluxes ADD strictly.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_IMG = ROOT / "docs" / "images" / "case5_planar_spiral_4l.svg"
OUT_JSON = ROOT / "cases" / "case5_planar_chidori_12v" / "planar_spiral_meta.json"
OUT_JS = ROOT / "cases" / "case5_planar_chidori_12v" / "build_planar_spiral_lceda.js"

BOARD_MM = 65.0
CX = CY = BOARD_MM / 2.0
R_IN = 5.5
R_OUT = 29.0
TW = 0.127
SP = 0.127
PITCH = TW + SP
N_PER_LAYER = int((R_OUT - R_IN) / PITCH)  # 92 turns
MM_TO_MIL = 39.37007874


def archimedean_points(r_start: float, r_end: float, turns: int, segs_per_turn: int = 36, theta0: float = 0.0) -> list[tuple[float, float]]:
    total = turns * segs_per_turn
    pts: list[tuple[float, float]] = []
    for i in range(total + 1):
        f = i / total
        r = r_start + (r_end - r_start) * f
        th = theta0 + f * turns * 2.0 * math.pi  # ALWAYS increasing angle => CCW (+Z flux!)
        pts.append((round(CX + r * math.cos(th), 4), round(CY + r * math.sin(th), 4)))
    return pts


def wheeler_inductance_uH(r_in: float, r_out: float, n_tot: int) -> float:
    d_in, d_out = 2 * r_in * 1e-3, 2 * r_out * 1e-3
    d_avg = 0.5 * (d_in + d_out)
    rho = (d_out - d_in) / (d_out + d_in)
    mu0 = 4.0 * math.pi * 1e-7
    return 0.5 * mu0 * (n_tot ** 2) * d_avg * (math.log(2.46 / rho) + 0.20 * (rho ** 2)) * 1e6


def main() -> None:
    l1_pts = archimedean_points(R_OUT, R_IN, N_PER_LAYER, segs_per_turn=48)
    l2_pts = archimedean_points(R_IN, R_OUT, N_PER_LAYER, segs_per_turn=48)
    l3_pts = archimedean_points(R_OUT, R_IN, N_PER_LAYER, segs_per_turn=48)
    pri_pts = archimedean_points(25.0, 29.8, 3, segs_per_turn=64, theta0=math.pi / 4)

    n_tot = N_PER_LAYER * 3
    L_uH = wheeler_inductance_uH(R_IN, R_OUT, n_tot)
    d_avg_m = (R_IN + R_OUT) * 1e-3
    len_m = n_tot * math.pi * d_avg_m
    t_avg = (35e-6 + 17.5e-6 + 17.5e-6) / 3.0
    R_dc = 1.72e-8 * len_m / ((TW * 1e-3) * t_avg)
    f0_7pf = 1.0 / (2.0 * math.pi * math.sqrt(L_uH * 1e-6 * 7e-12)) / 1e6
    f0_9pf = 1.0 / (2.0 * math.pi * math.sqrt(L_uH * 1e-6 * 9e-12)) / 1e6

    meta = {
        "board_mm": BOARD_MM,
        "layers": 4,
        "secondary": {
            "layers_used": ["L1 Top", "L2 Inner1", "L3 Inner2"],
            "r_in_mm": R_IN,
            "r_out_mm": R_OUT,
            "track_width_mm": TW,
            "spacing_mm": SP,
            "turns_per_layer": N_PER_LAYER,
            "total_turns": n_tot,
            "flux_direction": "CCW (+Z additive on all 3 layers)",
            "inductance_uH": round(L_uH, 1),
            "copper_length_m": round(len_m, 1),
            "rdc_ohm_est": round(R_dc, 1),
            "f0_mhz_7to9pf": [round(f0_9pf, 2), round(f0_7pf, 2)],
        },
        "primary": {
            "layer": "L4 Bottom",
            "turns": 3,
            "r_in_mm": 25.0,
            "r_out_mm": 29.8,
            "track_width_mm": 1.2,
            "hv_clearance_mm": 19.5,
        },
        "mounting": {
            "center_hv_hole_mm": 3.0,
            "corner_m3_holes_mm": [[4.5, 4.5], [60.5, 4.5], [4.5, 60.5], [60.5, 60.5]],
        },
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Emit clean SVG preview (showing both L1 golden pancake spiral and L4 bottom primary ring!)
    sc = 6.0  # px per mm -> 65*6 = 390px panel
    W, H = 900, 506
    def path_d(pts: list[tuple[float, float]], ox: float, oy: float, step: int = 1) -> str:
        sub = pts[::step]
        return "M " + " L ".join(f"{ox + x*sc:.2f},{oy + (BOARD_MM-y)*sc:.2f}" for x, y in sub)

    holes_svg = lambda ox, oy: "".join(
        f'<circle cx="{ox + hx*sc:.1f}" cy="{oy + (BOARD_MM-hy)*sc:.1f}" r="{1.6*sc:.1f}" fill="#0b1120" stroke="#fbbf24" stroke-width="1.6"/>'
        for hx, hy in meta["mounting"]["corner_m3_holes_mm"]
    )
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}">
  <rect width="{W}" height="{H}" rx="16" fill="#070c18"/>
  <text x="450" y="34" text-anchor="middle" fill="#f8fafc" font-family="Microsoft YaHei, Arial, sans-serif" font-size="18" font-weight="700">Case5 65×65mm 4层免绕线平面蚊香盘 PCB（3层次级 + 1层打印初级）</text>
  <text x="450" y="56" text-anchor="middle" fill="#94a3b8" font-family="Microsoft YaHei, Arial, sans-serif" font-size="12">L1–L3 同向 CCW 串联 {n_tot} 匝 · L≈{L_uH/1000:.2f} mH · Rdc≈{R_dc:.0f}Ω · f0(7–9pF)≈{f0_9pf:.2f}–{f0_7pf:.2f} MHz · 适配嘉立创免费 4 层券</text>

  <!-- Left panel: Top ENIG gold pancake view -->
  <g transform="translate(36, 72)">
    <rect width="390" height="390" rx="15" fill="#131922" stroke="#f59e0b" stroke-width="2"/>
    <circle cx="195" cy="195" r="{R_OUT*sc:.1f}" fill="#1f1b10" stroke="#d97706" stroke-width="1"/>
    <path d="{path_d(l1_pts, 0, 0, step=1)}" fill="none" stroke="#eab308" stroke-width="0.82" stroke-opacity="0.92"/>
    <circle cx="195" cy="195" r="{R_IN*sc:.1f}" fill="#0b1120" stroke="#fbbf24" stroke-width="1.8"/>
    <circle cx="195" cy="195" r="{1.5*sc:.1f}" fill="#020617" stroke="#fde047" stroke-width="2.4"/>
    <circle cx="{(CX+R_OUT)*sc:.1f}" cy="195" r="4.5" fill="#34d399" stroke="#fff" stroke-width="1"/>
    <circle cx="{(CX+R_IN)*sc:.1f}" cy="195" r="3.6" fill="#a78bfa" stroke="#fff" stroke-width="0.9"/>
    {holes_svg(0, 0)}
    <text x="195" y="416" text-anchor="middle" fill="#fde68a" font-family="Microsoft YaHei, Arial, sans-serif" font-size="12.5" font-weight="600">L1 顶层（沉金/OSP 蚊香盘）· CCW 外→内 92 匝 → 中心高压针</text>
  </g>

  <!-- Right panel: Bottom L4 printed primary view -->
  <g transform="translate(474, 72)">
    <rect width="390" height="390" rx="15" fill="#0d2b24" stroke="#10b981" stroke-width="2"/>
    <circle cx="195" cy="195" r="{R_OUT*sc:.1f}" fill="none" stroke="#475569" stroke-dasharray="4 4" stroke-width="1"/>
    <path d="{path_d(pri_pts, 0, 0, step=1)}" fill="none" stroke="#38bdf8" stroke-width="{1.2*sc:.1f}" stroke-linecap="round"/>
    <circle cx="195" cy="195" r="{R_IN*sc:.1f}" fill="#0b1120" stroke="#64748b" stroke-width="1.4" stroke-dasharray="3 3"/>
    <circle cx="195" cy="195" r="{1.5*sc:.1f}" fill="#020617" stroke="#fde047" stroke-width="2.4"/>
    {holes_svg(0, 0)}
    <text x="195" y="148" text-anchor="middle" fill="#cbd5e1" font-family="Microsoft YaHei, Arial, sans-serif" font-size="11.5">高压中心净空 ≥19 mm</text>
    <text x="195" y="416" text-anchor="middle" fill="#bae6fd" font-family="Microsoft YaHei, Arial, sans-serif" font-size="12.5" font-weight="600">L4 底层（宽 1.2mm × 3 匝打印初级圈）· 免绕线直焊 PAD2</text>
  </g>
</svg>
'''
    OUT_IMG.parent.mkdir(parents=True, exist_ok=True)
    OUT_IMG.write_text(svg, encoding="utf-8")

    # Emit compact native JLCEDA Pro JS snippet (invocable via `lceda-pro invoke --ext-uuid eda --code-file`)
    js = f"""// Auto-generated by scripts/gen_planar_coil.py for JLCEDA Pro v4.1.70+
// Opens inside a 65x65mm 4-layer PCB document: creates L1-L3 CCW spiral secondary + L4 3-turn primary + vias.
const MM = {MM_TO_MIL};
const CX = {CX}, CY = {CY};
const R_IN = {R_IN}, R_OUT = {R_OUT}, TURNS = {N_PER_LAYER};
const TW_SEC = {TW} * MM;
const TW_PRI = 1.2 * MM;

function addSpiral(layerId, rStart, rEnd, turns, segsPerTurn, twMil, netName) {{
  const total = turns * segsPerTurn;
  let prev = null;
  let first = null;
  for (let i = 0; i <= total; i++) {{
    const f = i / total;
    const r = rStart + (rEnd - rStart) * f;
    const th = f * turns * Math.PI * 2;
    const x = (CX + r * Math.cos(th)) * MM;
    const y = (CY + r * Math.sin(th)) * MM;
    if (!first) first = [x, y];
    if (prev) {{
      // layerId: 1=Top, 15=Inner1, 16=Inner2, 2=Bottom (verify via doc format)
      eda.pcb_PrimitiveLine.create(netName, layerId, prev[0], prev[1], x, y, twMil, false);
    }}
    prev = [x, y];
  }}
  return {{ start: first, end: prev }};
}}

const s1 = addSpiral(1, R_OUT, R_IN, TURNS, 18, TW_SEC, 'SEC_COIL');
const s2 = addSpiral(15, R_IN, R_OUT, TURNS, 18, TW_SEC, 'SEC_COIL');
const s3 = addSpiral(16, R_OUT, R_IN, TURNS, 18, TW_SEC, 'SEC_COIL');
const p4 = addSpiral(2, 25.0, 29.8, 3, 36, TW_PRI, 'PRI_COIL');

await eda.pcb_PrimitiveVia.create('SEC_COIL', s1.end[0], s1.end[1], 0.25 * MM, 0.50 * MM);
await eda.pcb_PrimitiveVia.create('SEC_COIL', s2.end[0], s2.end[1], 0.25 * MM, 0.50 * MM);
await eda.pcb_Document.save();
return {{ ok: true, turns: TURNS * 3, L_uH: {round(L_uH, 1)}, s1, s2, s3, p4 }};
"""
    OUT_JS.write_text(js, encoding="utf-8")
    print(f"Generated:\n  {OUT_IMG} ({OUT_IMG.stat().st_size:,} B)\n  {OUT_JSON}\n  {OUT_JS}")
    print(f"  3L Secondary: {n_tot} turns, L={L_uH/1000:.2f} mH, Rdc={R_dc:.1f} Ω, f0(7-9pF)={f0_9pf:.2f}-{f0_7pf:.2f} MHz")


if __name__ == "__main__":
    main()
