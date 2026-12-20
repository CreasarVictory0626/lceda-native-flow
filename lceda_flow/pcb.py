"""100% Native JLCEDA Pro (.eprj3) PCB placement, real .efoo pad extraction,
native routing/pour synthesis, cold-start strict DRC verification, and manufacturing export."""

from __future__ import annotations

import base64
import json
import math
from pathlib import Path
from typing import Any

from .router import Keepout, PadRect, Segment, Via, route_board
from .session import LcedaSession

MM2MIL = 39.37007874


def _rounded_rect_poly_mil(w_mm: float, h_mm: float, r_mm: float, arc_steps: int = 6) -> list[Any]:
    """Closed polyline polygon [x0, y0, 'L', x1, y1, ...] accepted by PCB_PrimitivePolyline."""
    r = max(0.0, min(r_mm, w_mm * 0.4, h_mm * 0.4))
    pts: list[tuple[float, float]] = []
    if r <= 1e-4:
        pts = [(0.0, 0.0), (w_mm, 0.0), (w_mm, h_mm), (0.0, h_mm), (0.0, 0.0)]
    else:
        corners = [
            (w_mm - r, r, -math.pi / 2, 0.0),
            (w_mm - r, h_mm - r, 0.0, math.pi / 2),
            (r, h_mm - r, math.pi / 2, math.pi),
            (r, r, math.pi, 1.5 * math.pi),
        ]
        for cx, cy, a0, a1 in corners:
            for k in range(arc_steps + 1):
                ang = a0 + (a1 - a0) * (k / arc_steps)
                pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
        pts.append(pts[0])
    poly: list[Any] = [round(pts[0][0] * MM2MIL, 3), round(pts[0][1] * MM2MIL, 3), "L"]
    for px, py in pts[1:]:
        poly.extend([round(px * MM2MIL, 3), round(py * MM2MIL, 3)])
    return poly


def _polygon_outline_mil(points_mm: list[list[float]]) -> list[Any]:
    if not points_mm:
        raise ValueError("outline_points_mm 不能为空")
    poly: list[Any] = [round(points_mm[0][0] * MM2MIL, 3), round(points_mm[0][1] * MM2MIL, 3), "L"]
    for pt in points_mm[1:]:
        poly.extend([round(pt[0] * MM2MIL, 3), round(pt[1] * MM2MIL, 3)])
    if points_mm[-1] != points_mm[0]:
        poly.extend([round(points_mm[0][0] * MM2MIL, 3), round(points_mm[0][1] * MM2MIL, 3)])
    return poly


def sync_place_and_extract_pads(session: LcedaSession, spec: dict[str, Any]) -> dict[str, Any]:
    """Import schematic changes silently, draw outline & keepout regions, place/rotate components,
    save + wait + refetch, and return REAL native .efoo pad envelopes in mm!"""
    board = spec["board"]
    bw, bh = float(board["width_mm"]), float(board["height_mm"])
    outline_pts = board.get("outline_points_mm")
    outline_poly = (
        _polygon_outline_mil(outline_pts)
        if outline_pts
        else _rounded_rect_poly_mil(bw, bh, float(board.get("corner_radius_mm", 0.8)))
    )

    placements = [
        {
            "ref": c["ref"],
            "x": round(float(c["pcb"]["x_mm"]) * MM2MIL, 3),
            "y": round(float(c["pcb"]["y_mm"]) * MM2MIL, 3),
            "layer": int(c["pcb"].get("layer", 1)),
            "rot": float(c["pcb"].get("rot", 0)),
        }
        for c in spec["components"]
    ]

    keepout_defs = []
    for kz in board.get("keepout_zones") or []:
        x0, y0, x1, y1 = float(kz["x0_mm"]), float(kz["y0_mm"]), float(kz["x1_mm"]), float(kz["y1_mm"])
        rule_types = []
        if kz.get("no_components"):
            rule_types.append(2)  # NO_COMPONENTS
        if kz.get("no_wires"):
            rule_types.append(5)  # NO_WIRES
        if kz.get("no_pours"):
            rule_types.append(7)  # NO_POURS
        keepout_defs.append(
            {
                "name": kz.get("name", "keepout"),
                "layers": kz.get("layers", [1, 2]),
                "poly": [
                    round(x0 * MM2MIL, 3), round(y0 * MM2MIL, 3), "L",
                    round(x1 * MM2MIL, 3), round(y0 * MM2MIL, 3),
                    round(x1 * MM2MIL, 3), round(y1 * MM2MIL, 3),
                    round(x0 * MM2MIL, 3), round(y1 * MM2MIL, 3),
                    round(x0 * MM2MIL, 3), round(y0 * MM2MIL, 3),
                ],
                "ruleTypes": rule_types or [2],
            }
        )

    payload = {
        "outlinePoly": outline_poly,
        "placements": placements,
        "keepouts": keepout_defs,
        "designRules": spec.get("design_rules") or {},
        "mm2mil": MM2MIL,
    }

    js = r"""
const A = __CLI__.args;
const pcbs = (await eda.dmt_Pcb.getAllPcbsInfo()) || [];
if (!pcbs.length) throw new Error("工程中无 PCB 文档");
const tabId = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
if (eda.dmt_EditorControl.waitForDocumentReady && tabId) {
  await eda.dmt_EditorControl.waitForDocumentReady(tabId, 15000);
}
await new Promise(r => setTimeout(r, 800));

// Silent importChanges from schematic -> PCB
await eda.pcb_Document.importChanges(undefined, true);
await new Promise(r => setTimeout(r, 900));

// Clear old geometry (components stay synced)
for (const cls of [eda.pcb_PrimitiveLine, eda.pcb_PrimitiveVia, eda.pcb_PrimitivePour, eda.pcb_PrimitivePolyline, eda.pcb_PrimitiveString, eda.pcb_PrimitiveRegion]) {
  try {
    const ids = await cls.getAllPrimitiveId();
    if (ids && ids.length) await cls.delete(ids);
  } catch (e) {}
}

// Configure NetClasses if declared
const ncMap = (A.designRules && A.designRules.netclasses) || {};
const existingNC = new Set((await eda.pcb_Drc.getAllNetClasses()) || []);
for (const [ncName, ncDef] of Object.entries(ncMap)) {
  const nets = ncDef.nets || [];
  if (!nets.length) continue;
  try {
    if (!existingNC.has(ncName)) {
      await eda.pcb_Drc.createNetClass(ncName, nets);
    } else {
      await eda.pcb_Drc.addNetToNetClass(ncName, nets);
    }
  } catch (e) {}
}

// Draw board outline on BOARD_OUTLINE (11)
const outlinePoly = eda.pcb_MathPolygon.createPolygon(A.outlinePoly);
await eda.pcb_PrimitivePolyline.create("", 11, outlinePoly, 6, false);

// Draw native keepout regions
for (const kz of (A.keepouts || [])) {
  const poly = eda.pcb_MathPolygon.createPolygon(kz.poly);
  for (const lay of (kz.layers || [1, 2])) {
    await eda.pcb_PrimitiveRegion.create(lay, poly, kz.ruleTypes, kz.name, 6, false);
  }
}

// Place & rotate all components
let comps = (await eda.pcb_PrimitiveComponent.getAll()) || [];
const byRef = new Map();
for (const c of comps) byRef.set(String(c.getState_Designator()), c);

for (const pl of A.placements) {
  const c = byRef.get(pl.ref);
  if (!c) throw new Error("PCB 缺少原理图同步器件: " + pl.ref);
  await eda.pcb_PrimitiveComponent.modify(c.getState_PrimitiveId(), {
    layer: pl.layer,
    x: pl.x,
    y: pl.y,
    rotation: pl.rot,
  });
}

// Save + wait + re-fetch so rotated pad coordinates are 100% fresh!
await eda.pcb_Document.save();
await new Promise(r => setTimeout(r, 900));
comps = (await eda.pcb_PrimitiveComponent.getAll()) || [];

// Extract REAL native .efoo pad coordinates and sizes in mm
const pads = [];
const compsOut = [];
for (const c of comps) {
  const ref = String(c.getState_Designator());
  const layer = c.getState_Layer();
  compsOut.push({ ref, layer, x_mm: c.getState_X() / A.mm2mil, y_mm: c.getState_Y() / A.mm2mil, rot: c.getState_Rotation() });
  const cPads = (await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(c.getState_PrimitiveId())) || [];
  for (const p of cPads) {
    const net = String(p.getState_Net ? (p.getState_Net() || "") : "").trim();
    const num = String(p.getState_PadNumber ? p.getState_PadNumber() : "");
    const px = (p.getState_X ? p.getState_X() : 0) / A.mm2mil;
    const py = (p.getState_Y ? p.getState_Y() : 0) / A.mm2mil;
    const pLay = p.getState_Layer ? p.getState_Layer() : layer;
    // Pad layer 12 = Multi-Layer (through-hole)
    const normLayer = pLay === 12 ? 0 : (pLay === 2 ? 2 : 1);
    let pw = 0.8, ph = 0.8;
    try {
      const shape = p.getState_Pad ? p.getState_Pad() : null;
      if (Array.isArray(shape) && shape.length >= 3) {
        const rw = Math.max(0.25, Number(shape[1]) / A.mm2mil);
        const rh = Math.max(0.25, Number(shape[2]) / A.mm2mil);
        const pRot = ((p.getState_Rotation ? p.getState_Rotation() : 0) || 0) * Math.PI / 180;
        const cA = Math.abs(Math.cos(pRot));
        const sA = Math.abs(Math.sin(pRot));
        pw = rw * cA + rh * sA;
        ph = rw * sA + rh * cA;
      }
    } catch (e) {}
    pads.push({ ref, num, net, layer: normLayer, cx: px, cy: py, w: pw, h: ph });
  }
}

await eda.pcb_Document.save();
return { pcbUuid: pcbs[0].uuid, compCount: comps.length, comps: compsOut, pads };
"""
    return session.invoke(js, args=payload, timeout_ms=120000)


def apply_routes_pours_and_silk(
    session: LcedaSession,
    spec: dict[str, Any],
    segments: list[Segment],
    vias: list[Via],
) -> dict[str, Any]:
    """Write tracks, vias, copper pours (with rebuildCopperRegion), and silkscreen cleanly."""
    board = spec["board"]
    bw, bh = float(board["width_mm"]), float(board["height_mm"])

    tracks_js = [
        [s.net, s.layer, round(s.x1 * MM2MIL, 3), round(s.y1 * MM2MIL, 3), round(s.x2 * MM2MIL, 3), round(s.y2 * MM2MIL, 3), round(s.width * MM2MIL, 3)]
        for s in segments
    ]
    vias_js = [
        [v.net, round(v.x * MM2MIL, 3), round(v.y * MM2MIL, 3), round(v.drill * MM2MIL, 3), round(v.diameter * MM2MIL, 3)]
        for v in vias
    ]
    pours_js = []
    for pr in board.get("copper_pours") or []:
        m = float(pr.get("margin_mm", 0.35))
        x0, y0, x1, y1 = m * MM2MIL, m * MM2MIL, (bw - m) * MM2MIL, (bh - m) * MM2MIL
        pours_js.append(
            {
                "net": pr["net"],
                "layer": int(pr.get("layer", 2)),
                "name": pr.get("name", f"{pr['net']}_POUR"),
                "poly": [
                    round(x0, 3), round(y0, 3), "L",
                    round(x1, 3), round(y0, 3),
                    round(x1, 3), round(y1, 3),
                    round(x0, 3), round(y1, 3),
                    round(x0, 3), round(y0, 3),
                ],
            }
        )
    silks_js = [
        {
            "layer": int(s.get("layer", 3)),
            "x": round(float(s["x_mm"]) * MM2MIL, 3),
            "y": round(float(s["y_mm"]) * MM2MIL, 3),
            "text": str(s["text"]),
            "size": float(s.get("size_mil", 34)),
            "lw": float(s.get("line_width_mil", 6)),
            "rot": float(s.get("rot", 0)),
            "mirror": bool(s.get("layer", 3) == 4),
        }
        for s in board.get("silkscreen") or []
    ]

    js = r"""
const A = __CLI__.args;
const pcbs = (await eda.dmt_Pcb.getAllPcbsInfo()) || [];
await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await new Promise(r => setTimeout(r, 600));

// Remove previous tracks/vias/pours/strings (keep outline, regions, components!)
for (const cls of [eda.pcb_PrimitiveLine, eda.pcb_PrimitiveVia, eda.pcb_PrimitivePour, eda.pcb_PrimitiveString]) {
  try {
    const ids = await cls.getAllPrimitiveId();
    if (ids && ids.length) await cls.delete(ids);
  } catch (e) {}
}

let trackCount = 0;
for (const [net, layer, x1, y1, x2, y2, lw] of A.tracks) {
  if (Math.hypot(x2 - x1, y2 - y1) < 0.05) continue;
  await eda.pcb_PrimitiveLine.create(net, layer, x1, y1, x2, y2, lw, false);
  trackCount++;
}

let viaCount = 0;
for (const [net, x, y, dr, dm] of A.vias) {
  await eda.pcb_PrimitiveVia.create(net, x, y, dr, dm);
  viaCount++;
}

for (const pr of A.pours) {
  const poly = eda.pcb_MathPolygon.createPolygon(pr.poly);
  await eda.pcb_PrimitivePour.create(pr.net, pr.layer, poly, "solid", false, pr.name, 1, 8, false);
}
const allPours = (await eda.pcb_PrimitivePour.getAll()) || [];
for (const p of allPours) {
  if (p.rebuildCopperRegion) await p.rebuildCopperRegion();
}

for (const s of A.silks) {
  await eda.pcb_PrimitiveString.create(s.layer, s.x, s.y, s.text, "default", s.size, s.lw, 5, s.rot, false, 0, s.mirror, false);
}

await eda.pcb_Document.save();
await new Promise(r => setTimeout(r, 800));
// Reopen PCB tab once so connectivity & copper pours rebuild cleanly before DRC check
try {
  const tabs0 = (await eda.dmt_EditorControl.getTabsBySplitScreenId()) || [];
  const pcbTab = tabs0.find(t => t.documentType === 3);
  if (pcbTab) {
    await eda.dmt_EditorControl.closeDocument(pcbTab.tabId);
    await new Promise(r => setTimeout(r, 600));
    await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
    await new Promise(r => setTimeout(r, 1200));
    const pours2 = (await eda.pcb_PrimitivePour.getAll()) || [];
    for (const p of pours2) {
      if (p.rebuildCopperRegion) await p.rebuildCopperRegion();
    }
  }
} catch (e) {}
await eda.pcb_Document.save();
await new Promise(r => setTimeout(r, 900));

const ratlines = eda.pcb_Document.getRatlines ? await eda.pcb_Document.getRatlines() : null;
const drcVerbose = await eda.pcb_Drc.check(true, false, true);
const drcBool = await eda.pcb_Drc.check(true, false, false);
return {
  trackCount,
  viaCount,
  pourCount: allPours.length,
  ratlineCount: ratlines ? ratlines.total : -1,
  pcbDrcBool: drcBool,
  pcbDrcGroups: Array.isArray(drcVerbose) ? drcVerbose.length : -1,
  pcbDrcVerbose: Array.isArray(drcVerbose) ? drcVerbose.slice(0, 20) : drcVerbose,
};
"""
    return session.invoke(js, args={"tracks": tracks_js, "vias": vias_js, "pours": pours_js, "silks": silks_js}, timeout_ms=180000)


def export_manufacturing_artifacts(
    session: LcedaSession,
    project_name: str,
    out_dir: str | Path,
) -> dict[str, Any]:
    """Export native Gerber zip, BOM .xlsx, CPL .xlsx, .epro2, and PCB canvas PNG headlessly."""
    out = Path(out_dir)
    mfg = out / "manufacturing"
    mfg.mkdir(parents=True, exist_ok=True)

    js = r"""
async function toB64(blob) {
  if (!blob) return null;
  const buf = new Uint8Array(await blob.arrayBuffer());
  let bin = "";
  const chunk = 0x8000;
  for (let i = 0; i < buf.length; i += chunk) {
    bin += String.fromCharCode.apply(null, buf.subarray(i, i + chunk));
  }
  return btoa(bin);
}

const name = __CLI__.args.name;
const pcbs = (await eda.dmt_Pcb.getAllPcbsInfo()) || [];
const tabId = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
if (eda.dmt_EditorControl.waitForDocumentReady && tabId) {
  await eda.dmt_EditorControl.waitForDocumentReady(tabId, 15000);
}
await new Promise(r => setTimeout(r, 800));
if (eda.dmt_EditorControl.zoomToAllPrimitives) {
  try { await eda.dmt_EditorControl.zoomToAllPrimitives(); await new Promise(r => setTimeout(r, 400)); } catch (e) {}
}

const gerber = await eda.pcb_ManufactureData.getGerberFile("Gerber_LCEDA_" + name);
const bom = await eda.pcb_ManufactureData.getBomFile("BOM_LCEDA_" + name, "xlsx");
const cpl = await eda.pcb_ManufactureData.getPickAndPlaceFile("CPL_LCEDA_" + name, "xlsx", "mm");
const epro2 = await eda.sys_FileManager.getProjectFile(name, undefined, "epro2");
let png = null;
try {
  png = await eda.dmt_EditorControl.getCurrentRenderedAreaImage(tabId);
} catch (e) {}

return {
  gerber: await toB64(gerber),
  bom: await toB64(bom),
  cpl: await toB64(cpl),
  epro2: await toB64(epro2),
  png: await toB64(png),
};
"""
    res = session.invoke(js, args={"name": project_name}, timeout_ms=180000)
    saved: dict[str, str] = {}
    targets = {
        "gerber": mfg / f"Gerber_LCEDA_{project_name}.zip",
        "bom": mfg / f"BOM_LCEDA_{project_name}.xlsx",
        "cpl": mfg / f"CPL_LCEDA_{project_name}.xlsx",
        "epro2": out / f"{project_name}.epro2",
        "png": out / f"{project_name}_pcb.png",
    }
    for key, path in targets.items():
        b64 = res.get(key)
        if b64:
            path.write_bytes(base64.b64decode(b64))
            saved[key] = str(path)
    return saved


def cold_start_verify(eprj3_path: str | Path, binary: str | None = None) -> dict[str, Any]:
    """Cold-start reopen .eprj3 in a fresh headless session and run strict sch_Drc + pcb_Drc."""
    sess = LcedaSession(binary=binary)
    try:
        sess.open_headless(project_path=eprj3_path)
        js = r"""
if (eda.dmt_Project.waitForReady) {
  try { await eda.dmt_Project.waitForReady(15000); } catch (e) {}
}
let schPages = [];
let pcbs = [];
for (let i = 0; i < 40; i++) {
  schPages = (await eda.dmt_Schematic.getAllSchematicPagesInfo()) || [];
  pcbs = (await eda.dmt_Pcb.getAllPcbsInfo()) || [];
  if (schPages.length && pcbs.length) break;
  await new Promise(r => setTimeout(r, 500));
}
if (!schPages.length || !pcbs.length) {
  throw new Error("冷启动重开后缺少原理图或 PCB 文档");
}
const sTab = await eda.dmt_EditorControl.openDocument(schPages[0].uuid);
if (eda.dmt_EditorControl.waitForDocumentReady && sTab) {
  await eda.dmt_EditorControl.waitForDocumentReady(sTab, 15000);
}
await new Promise(r => setTimeout(r, 800));
const schBool = await eda.sch_Drc.check(true, false, false);
const schItems = await eda.sch_Drc.check(true, false, true);

const pTab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
if (eda.dmt_EditorControl.waitForDocumentReady && pTab) {
  await eda.dmt_EditorControl.waitForDocumentReady(pTab, 15000);
}
await new Promise(r => setTimeout(r, 800));
const pcbBool = await eda.pcb_Drc.check(true, false, false);
const pcbGroups = await eda.pcb_Drc.check(true, false, true);
const ratlines = eda.pcb_Document.getRatlines ? await eda.pcb_Document.getRatlines() : null;

return {
  cold_start: true,
  sch_bool: schBool,
  sch_errors: Array.isArray(schItems) ? schItems.length : (schBool ? 0 : -1),
  sch_items: Array.isArray(schItems) ? schItems.slice(0, 20) : schItems,
  pcb_bool: pcbBool,
  pcb_errors: Array.isArray(pcbGroups) ? pcbGroups.length : (pcbBool ? 0 : -1),
  pcb_groups: Array.isArray(pcbGroups) ? pcbGroups.slice(0, 20) : pcbGroups,
  ratline_count: ratlines ? ratlines.total : -1,
};
"""
        return sess.invoke(js, timeout_ms=120000)
    finally:
        sess.stop()


def build_router_inputs(
    spec: dict[str, Any],
    extracted_pads: list[dict[str, Any]],
) -> tuple[list[PadRect], list[Keepout]]:
    pads = [
        PadRect(
            ref=str(p["ref"]),
            num=str(p["num"]),
            net=str(p["net"]),
            layer=int(p["layer"]),
            cx=float(p["cx"]),
            cy=float(p["cy"]),
            w=float(p["w"]),
            h=float(p["h"]),
        )
        for p in extracted_pads
    ]
    keepouts = [
        Keepout(
            name=str(kz.get("name", "keepout")),
            x0=float(kz["x0_mm"]),
            y0=float(kz["y0_mm"]),
            x1=float(kz["x1_mm"]),
            y1=float(kz["y1_mm"]),
            layers=tuple(int(x) for x in (kz.get("layers") or [1, 2])),
            no_wires=bool(kz.get("no_wires", False)),
            no_vias=bool(kz.get("no_vias", False)),
        )
        for kz in (spec.get("board") or {}).get("keepout_zones") or []
    ]
    return pads, keepouts


def save_route_snapshot(path: str | Path, segments: list[Segment], vias: list[Via]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "segments": [s.__dict__ for s in segments],
        "vias": [v.__dict__ for v in vias],
    }
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def load_route_snapshot(path: str | Path) -> tuple[list[Segment], list[Via]]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    segs = [Segment(**s) for s in data.get("segments") or []]
    vias = [Via(**v) for v in data.get("vias") or []]
    return segs, vias


def run_routing_for_spec(
    spec: dict[str, Any],
    extracted_pads: list[dict[str, Any]],
    snapshot_path: str | Path | None = None,
    reroute_nets: set[str] | None = None,
) -> dict[str, Any]:
    board = spec["board"]
    routing = spec.get("routing") or {}
    pads, keepouts = build_router_inputs(spec, extracted_pads)
    skip_nets = set(routing.get("skip_pour_nets") or [])
    frozen_segs, frozen_vias = None, None
    if snapshot_path and Path(snapshot_path).is_file() and reroute_nets is not None:
        frozen_segs, frozen_vias = load_route_snapshot(snapshot_path)
    return route_board(
        board_w=float(board["width_mm"]),
        board_h=float(board["height_mm"]),
        num_layers=int(board.get("layers", 2)),
        pads=pads,
        keepouts=keepouts,
        rules=spec.get("design_rules") or {},
        grid_mm=float(routing.get("grid_mm", 0.25)),
        max_iterations=int(routing.get("max_iterations", 25)),
        skip_nets=skip_nets,
        frozen_segments=frozen_segs,
        frozen_vias=frozen_vias,
        reroute_nets=reroute_nets,
    )
