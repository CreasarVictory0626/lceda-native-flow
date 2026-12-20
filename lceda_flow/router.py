"""Zero-dependency pure-Python multi-layer A* / PathFinder negotiated router + surgical incremental patcher."""

from __future__ import annotations

import heapq
import math
import time
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class PadRect:
    ref: str
    num: str
    net: str
    layer: int  # 1=Top, 2=Bottom, 0=Multi-layer(through-hole)
    cx: float
    cy: float
    w: float
    h: float


@dataclass(frozen=True)
class Keepout:
    name: str
    x0: float
    y0: float
    x1: float
    y1: float
    layers: tuple[int, ...]
    no_wires: bool
    no_vias: bool


@dataclass(frozen=True)
class Segment:
    net: str
    layer: int
    x1: float
    y1: float
    x2: float
    y2: float
    width: float
    frozen: bool = False


@dataclass(frozen=True)
class Via:
    net: str
    x: float
    y: float
    diameter: float
    drill: float
    frozen: bool = False


def _layer_idx(layer_id: int, num_layers: int) -> int:
    # Map JLCEDA copper layers to router indices: 1(Top)->0, 2(Bottom)->num_layers-1
    if layer_id == 1:
        return 0
    if layer_id == 2:
        return num_layers - 1
    return min(max(layer_id - 1, 0), num_layers - 1)


def _idx_to_layer(idx: int, num_layers: int) -> int:
    if idx == 0:
        return 1
    if idx == num_layers - 1:
        return 2
    return idx + 1


def _net_rule(net: str, rules: dict[str, Any]) -> tuple[float, float]:
    default_w = float(rules.get("default_track_width_mm", 0.25))
    default_c = float(rules.get("default_clearance_mm", 0.20))
    for nc in (rules.get("netclasses") or {}).values():
        if net in (nc.get("nets") or []):
            return float(nc.get("track_width_mm", default_w)), float(nc.get("clearance_mm", default_c))
    return default_w, default_c


def _point_in_rect(x: float, y: float, x0: float, y0: float, x1: float, y1: float) -> bool:
    return x0 <= x <= x1 and y0 <= y <= y1


def _merge_collinear(segments: list[Segment]) -> list[Segment]:
    """Merge adjacent collinear segments on the same net/layer/width/frozen flag."""
    if not segments:
        return []
    merged: list[Segment] = []
    cur = segments[0]
    for nxt in segments[1:]:
        if (
            cur.net == nxt.net
            and cur.layer == nxt.layer
            and abs(cur.width - nxt.width) < 1e-6
            and cur.frozen == nxt.frozen
            and abs(cur.x2 - nxt.x1) < 1e-6
            and abs(cur.y2 - nxt.y1) < 1e-6
        ):
            dx1, dy1 = cur.x2 - cur.x1, cur.y2 - cur.y1
            dx2, dy2 = nxt.x2 - nxt.x1, nxt.y2 - nxt.y1
            cross = abs(dx1 * dy2 - dy1 * dx2)
            dot = dx1 * dx2 + dy1 * dy2
            if cross < 1e-7 and dot >= 0:
                cur = Segment(cur.net, cur.layer, cur.x1, cur.y1, nxt.x2, nxt.y2, cur.width, cur.frozen)
                continue
        merged.append(cur)
        cur = nxt
    merged.append(cur)
    return merged


def _build_mst_pairs(pads: list[PadRect]) -> list[tuple[PadRect, PadRect]]:
    """Prim MST over pad centers so multi-pin nets route shortest spanning edges."""
    if len(pads) < 2:
        return []
    visited = {0}
    pairs: list[tuple[PadRect, PadRect]] = []
    while len(visited) < len(pads):
        best = None
        for i in visited:
            pi = pads[i]
            for j in range(len(pads)):
                if j in visited:
                    continue
                pj = pads[j]
                d = abs(pi.cx - pj.cx) + abs(pi.cy - pj.cy) + (0.0 if pi.layer == pj.layer or pi.layer == 0 or pj.layer == 0 else 1.5)
                if best is None or d < best[0]:
                    best = (d, i, j)
        assert best is not None
        _, i, j = best
        visited.add(j)
        pairs.append((pads[i], pads[j]))
    return pairs


def _seg_dist(ax1: float, ay1: float, ax2: float, ay2: float, bx1: float, by1: float, bx2: float, by2: float) -> float:
    """Exact minimum Euclidean distance between two 2D line segments."""
    def _orient(px: float, py: float, qx: float, qy: float, rx: float, ry: float) -> float:
        return (qy - py) * (rx - qx) - (qx - px) * (ry - qy)

    def _on_seg(px: float, py: float, qx: float, qy: float, rx: float, ry: float) -> bool:
        return min(px, rx) - 1e-9 <= qx <= max(px, rx) + 1e-9 and min(py, ry) - 1e-9 <= qy <= max(py, ry) + 1e-9

    def _pt_seg(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
        dx, dy = x2 - x1, y2 - y1
        l2 = dx * dx + dy * dy
        if l2 < 1e-12:
            return math.hypot(px - x1, py - y1)
        t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / l2))
        return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))

    o1 = _orient(ax1, ay1, ax2, ay2, bx1, by1)
    o2 = _orient(ax1, ay1, ax2, ay2, bx2, by2)
    o3 = _orient(bx1, by1, bx2, by2, ax1, ay1)
    o4 = _orient(bx1, by1, bx2, by2, ax2, ay2)
    if (o1 > 0) != (o2 > 0) and (o3 > 0) != (o4 > 0):
        return 0.0
    if abs(o1) < 1e-9 and _on_seg(ax1, ay1, bx1, by1, ax2, ay2):
        return 0.0
    if abs(o2) < 1e-9 and _on_seg(ax1, ay1, bx2, by2, ax2, ay2):
        return 0.0
    if abs(o3) < 1e-9 and _on_seg(bx1, by1, ax1, ay1, bx2, by2):
        return 0.0
    if abs(o4) < 1e-9 and _on_seg(bx1, by1, ax2, ay2, bx2, by2):
        return 0.0
    return min(
        _pt_seg(ax1, ay1, bx1, by1, bx2, by2),
        _pt_seg(ax2, ay2, bx1, by1, bx2, by2),
        _pt_seg(bx1, by1, ax1, ay1, ax2, ay2),
        _pt_seg(bx2, by2, ax1, ay1, ax2, ay2),
    )


def _find_exact_conflicts(
    net_routes: dict[str, tuple[list[Segment], list[Via], list[tuple[int, int, int]]]],
    rules: dict[str, Any],
) -> set[str]:
    """Check exact geometric clearance between different nets' segments & vias (catches off-grid stubs and crossings!)."""
    bad: set[str] = set()
    nets = sorted(net_routes.keys())
    for i in range(len(nets)):
        na = nets[i]
        segs_a, vias_a, _ = net_routes[na]
        _, ca = _net_rule(na, rules)
        for j in range(i + 1, len(nets)):
            nb = nets[j]
            segs_b, vias_b, _ = net_routes[nb]
            _, cb = _net_rule(nb, rules)
            req_clr = max(ca, cb)
            hit = False
            for sa in segs_a:
                for sb in segs_b:
                    if sa.layer != sb.layer:
                        continue
                    need = (sa.width + sb.width) * 0.5 + req_clr - 0.005
                    if _seg_dist(sa.x1, sa.y1, sa.x2, sa.y2, sb.x1, sb.y1, sb.x2, sb.y2) < need:
                        hit = True
                        break
                if hit:
                    break
            if not hit:
                for va in vias_a:
                    for sb in segs_b:
                        need = (va.diameter + sb.width) * 0.5 + req_clr - 0.005
                        if _seg_dist(va.x, va.y, va.x, va.y, sb.x1, sb.y1, sb.x2, sb.y2) < need:
                            hit = True
                            break
                    if hit:
                        break
            if not hit:
                for vb in vias_b:
                    for sa in segs_a:
                        need = (vb.diameter + sa.width) * 0.5 + req_clr - 0.005
                        if _seg_dist(vb.x, vb.y, vb.x, vb.y, sa.x1, sa.y1, sa.x2, sa.y2) < need:
                            hit = True
                            break
                    if hit:
                        break
            if not hit:
                for va in vias_a:
                    for vb in vias_b:
                        need = (va.diameter + vb.diameter) * 0.5 + req_clr - 0.005
                        if math.hypot(va.x - vb.x, va.y - vb.y) < need:
                            hit = True
                            break
                    if hit:
                        break
            if hit:
                bad.add(na)
                bad.add(nb)
    return bad


def _raster_seg_cells(
    x1: float, y1: float, x2: float, y2: float,
    inflate: float, grid: float, nx: int, ny: int,
) -> list[tuple[int, int]]:
    min_x = min(x1, x2) - inflate
    max_x = max(x1, x2) + inflate
    min_y = min(y1, y2) - inflate
    max_y = max(y1, y2) + inflate
    ix0 = max(0, int(math.floor(min_x / grid)))
    ix1 = min(nx - 1, int(math.ceil(max_x / grid)))
    iy0 = max(0, int(math.floor(min_y / grid)))
    iy1 = min(ny - 1, int(math.ceil(max_y / grid)))
    dx, dy = x2 - x1, y2 - y1
    seg_len2 = dx * dx + dy * dy
    inf2 = inflate * inflate
    cells: list[tuple[int, int]] = []
    for ix in range(ix0, ix1 + 1):
        px = ix * grid
        for iy in range(iy0, iy1 + 1):
            py = iy * grid
            if seg_len2 < 1e-12:
                dist2 = (px - x1) ** 2 + (py - y1) ** 2
            else:
                t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / seg_len2))
                qx, qy = x1 + t * dx, y1 + t * dy
                dist2 = (px - qx) ** 2 + (py - qy) ** 2
            if dist2 <= inf2 + 1e-9:
                cells.append((ix, iy))
    return cells


def route_board(
    board_w: float,
    board_h: float,
    num_layers: int,
    pads: list[PadRect],
    keepouts: list[Keepout],
    rules: dict[str, Any],
    grid_mm: float = 0.25,
    max_iterations: int = 20,
    skip_nets: set[str] | None = None,
    frozen_segments: list[Segment] | None = None,
    frozen_vias: list[Via] | None = None,
    reroute_nets: set[str] | None = None,
) -> dict[str, Any]:
    """Route nets with negotiated A* congestion.

    In surgical incremental patch mode, pass ``frozen_segments``, ``frozen_vias``,
    and ``reroute_nets``: all segments/vias belonging to nets NOT in ``reroute_nets``
    stay locked as static obstacles and are returned untouched with ``frozen=True``.
    """
    t_start = time.perf_counter()
    skip = set(skip_nets or ())
    edge_margin = float(rules.get("min_board_edge_mm", 0.35))
    via_d = float(rules.get("via_diameter_mm", 0.60))
    via_drill = float(rules.get("via_drill_mm", 0.30))

    nx = int(math.floor(board_w / grid_mm)) + 1
    ny = int(math.floor(board_h / grid_mm)) + 1
    nl = 2 if num_layers <= 2 else num_layers

    # Keep locked geometry from frozen snapshot
    kept_segs: list[Segment] = []
    kept_vias: list[Via] = []
    if frozen_segments is not None and reroute_nets is not None:
        kept_segs = [
            Segment(s.net, s.layer, s.x1, s.y1, s.x2, s.y2, s.width, True)
            for s in frozen_segments
            if s.net not in reroute_nets
        ]
    if frozen_vias is not None and reroute_nets is not None:
        kept_vias = [
            Via(v.net, v.x, v.y, v.diameter, v.drill, True)
            for v in frozen_vias
            if v.net not in reroute_nets
        ]

    # Group pads by net
    pads_by_net: dict[str, list[PadRect]] = {}
    for p in pads:
        if not p.net or p.net.upper() == "NC":
            continue
        pads_by_net.setdefault(p.net, []).append(p)

    # Determine which nets to route now
    nets_to_route: list[str] = []
    for net, plist in sorted(pads_by_net.items()):
        if net in skip or len(plist) < 2:
            continue
        if reroute_nets is not None and net not in reroute_nets:
            continue
        nets_to_route.append(net)

    # Sort shorter nets first for cleaner routing
    nets_to_route.sort(key=lambda n: sum(abs(a.cx - b.cx) + abs(a.cy - b.cy) for a, b in _build_mst_pairs(pads_by_net[n])))

    # Precompute static boundary & keepout masks
    # static_block[l][ix][iy] holds either None (free) or "BOUND" / "KEEPOUT"
    no_wire_mask = [[[False] * ny for _ in range(nx)] for _ in range(nl)]
    no_via_mask = [[False] * ny for _ in range(nx)]
    for ix in range(nx):
        px = ix * grid_mm
        for iy in range(ny):
            py = iy * grid_mm
            if px < edge_margin or px > board_w - edge_margin or py < edge_margin or py > board_h - edge_margin:
                for l in range(nl):
                    no_wire_mask[l][ix][iy] = True
                no_via_mask[ix][iy] = True
                continue
            for kz in keepouts:
                if kz.no_vias and _point_in_rect(px, py, kz.x0 - via_d * 0.6, kz.y0 - via_d * 0.6, kz.x1 + via_d * 0.6, kz.y1 + via_d * 0.6):
                    no_via_mask[ix][iy] = True
                if kz.no_wires:
                    for lay_id in kz.layers:
                        li = _layer_idx(lay_id, nl)
                        if _point_in_rect(px, py, kz.x0 - 0.15, kz.y0 - 0.15, kz.x1 + 0.15, kz.y1 + 0.15):
                            no_wire_mask[li][ix][iy] = True

    # Build static obstacle lookup by net (pads + frozen traces/vias)
    def build_static_obstacles(target_net: str, tw: float, clr: float) -> tuple[list[list[list[bool]]], list[list[bool]]]:
        blocked = [[[no_wire_mask[l][ix][iy] for iy in range(ny)] for ix in range(nx)] for l in range(nl)]
        vblocked = [[no_via_mask[ix][iy] for iy in range(ny)] for ix in range(nx)]
        pad_inf = tw * 0.5 + clr
        via_inf = via_d * 0.5 + clr

        for p in pads:
            if p.net == target_net:
                continue
            x0, x1 = p.cx - p.w * 0.5 - pad_inf, p.cx + p.w * 0.5 + pad_inf
            y0, y1 = p.cy - p.h * 0.5 - pad_inf, p.cy + p.h * 0.5 + pad_inf
            ix0, ix1 = max(0, int(math.floor(x0 / grid_mm))), min(nx - 1, int(math.ceil(x1 / grid_mm)))
            iy0, iy1 = max(0, int(math.floor(y0 / grid_mm))), min(ny - 1, int(math.ceil(y1 / grid_mm)))
            layers = list(range(nl)) if p.layer == 0 else [_layer_idx(p.layer, nl)]
            for ix in range(ix0, ix1 + 1):
                for iy in range(iy0, iy1 + 1):
                    for l in layers:
                        blocked[l][ix][iy] = True
            # Vias need slightly larger clearance around other-net pads
            vx0, vx1 = p.cx - p.w * 0.5 - via_inf, p.cx + p.w * 0.5 + via_inf
            vy0, vy1 = p.cy - p.h * 0.5 - via_inf, p.cy + p.h * 0.5 + via_inf
            for ix in range(max(0, int(math.floor(vx0 / grid_mm))), min(nx - 1, int(math.ceil(vx1 / grid_mm))) + 1):
                for iy in range(max(0, int(math.floor(vy0 / grid_mm))), min(ny - 1, int(math.ceil(vy1 / grid_mm))) + 1):
                    vblocked[ix][iy] = True

        for s in kept_segs:
            if s.net == target_net:
                continue
            li = _layer_idx(s.layer, nl)
            for ix, iy in _raster_seg_cells(s.x1, s.y1, s.x2, s.y2, s.width * 0.5 + tw * 0.5 + clr, grid_mm, nx, ny):
                blocked[li][ix][iy] = True
            for ix, iy in _raster_seg_cells(s.x1, s.y1, s.x2, s.y2, s.width * 0.5 + via_d * 0.5 + clr, grid_mm, nx, ny):
                vblocked[ix][iy] = True

        for v in kept_vias:
            if v.net == target_net:
                continue
            r_tr = v.diameter * 0.5 + tw * 0.5 + clr
            r_vv = v.diameter * 0.5 + via_d * 0.5 + clr
            for l in range(nl):
                for ix, iy in _raster_seg_cells(v.x, v.y, v.x, v.y, r_tr, grid_mm, nx, ny):
                    blocked[l][ix][iy] = True
            for ix, iy in _raster_seg_cells(v.x, v.y, v.x, v.y, r_vv, grid_mm, nx, ny):
                vblocked[ix][iy] = True
        return blocked, vblocked

    def nearest_free_cell(
        pad: PadRect,
        blocked: list[list[list[bool]]],
        tw: float,
        clr: float,
        other_segs: list[Segment] | None = None,
    ) -> tuple[int, int, int]:
        li = _layer_idx(pad.layer, nl) if pad.layer != 0 else 0
        ix = max(0, min(nx - 1, round(pad.cx / grid_mm)))
        iy = max(0, min(ny - 1, round(pad.cy / grid_mm)))
        if not blocked[li][ix][iy]:
            return (li, ix, iy)
        # Check exact pad-to-cell escape stub against OTHER-net pads AND already-routed tracks!
        cands: list[tuple[float, int, int, int]] = []
        for rad in range(1, 9):
            for dx in range(-rad, rad + 1):
                for dy in range(-rad, rad + 1):
                    if max(abs(dx), abs(dy)) != rad:
                        continue
                    tx, ty = ix + dx, iy + dy
                    if not (0 <= tx < nx and 0 <= ty < ny) or blocked[li][tx][ty]:
                        continue
                    gx, gy = tx * grid_mm, ty * grid_mm
                    # Strongly prefer axis-aligned straight escape along +X/-X/+Y/-Y
                    perp = min(abs(gx - pad.cx), abs(gy - pad.cy))
                    score = math.hypot(gx - pad.cx, gy - pad.cy) + perp * 3.0
                    cands.append((score, li, tx, ty))
        cands.sort()
        for _, cl, tx, ty in cands:
            gx, gy = tx * grid_mm, ty * grid_mm
            stub_ok = True
            for op in pads:
                if op.net == pad.net:
                    continue
                if op.layer != 0 and _layer_idx(op.layer, nl) != cl:
                    continue
                ex0, ex1 = op.cx - op.w * 0.5 - tw * 0.5 - clr + 0.01, op.cx + op.w * 0.5 + tw * 0.5 + clr - 0.01
                ey0, ey1 = op.cy - op.h * 0.5 - tw * 0.5 - clr + 0.01, op.cy + op.h * 0.5 + tw * 0.5 + clr - 0.01
                if (
                    _seg_dist(pad.cx, pad.cy, gx, gy, ex0, ey0, ex1, ey0) == 0.0
                    or _seg_dist(pad.cx, pad.cy, gx, gy, ex1, ey0, ex1, ey1) == 0.0
                    or _seg_dist(pad.cx, pad.cy, gx, gy, ex1, ey1, ex0, ey1) == 0.0
                    or _seg_dist(pad.cx, pad.cy, gx, gy, ex0, ey1, ex0, ey0) == 0.0
                    or (ex0 <= gx <= ex1 and ey0 <= gy <= ey1)
                ):
                    stub_ok = False
                    break
            if stub_ok and other_segs:
                for osg in other_segs:
                    if osg.net == pad.net or _layer_idx(osg.layer, nl) != cl:
                        continue
                    need = (tw + osg.width) * 0.5 + clr - 0.005
                    if _seg_dist(pad.cx, pad.cy, gx, gy, osg.x1, osg.y1, osg.x2, osg.y2) < need:
                        stub_ok = False
                        break
            if stub_ok:
                return (cl, tx, ty)
        return (cands[0][1], cands[0][2], cands[0][3]) if cands else (li, ix, iy)

    # Pre-cache static obstacle grids per net
    static_cache: dict[str, tuple[list[list[list[bool]]], list[list[bool]]]] = {}
    for net in nets_to_route:
        tw, clr = _net_rule(net, rules)
        static_cache[net] = build_static_obstacles(net, tw, clr)

    # PathFinder congestion history & occupancy maps (keyed by (l, ix, iy) -> set of nets)
    history: dict[tuple[int, int, int], float] = {}
    net_routes: dict[str, tuple[list[Segment], list[Via], list[tuple[int, int, int]]]] = {}
    conflicts = 0
    unrouted: list[str] = []

    dirs = [(1, 0), (-1, 0), (0, 1), (0, -1)]
    iters_used = 0

    for it in range(1, max_iterations + 1):
        iters_used = it
        # Build inflated clearance occupancy from current active net_routes
        occ: dict[tuple[int, int, int], list[str]] = {}
        for n, (_, _, cells) in net_routes.items():
            for c in cells:
                occ.setdefault(c, []).append(n)

        exact_bad = _find_exact_conflicts(net_routes, rules) if it > 1 else set()
        conflicts = len(exact_bad)
        if it > 1 and conflicts == 0 and not unrouted:
            break

        # Update history penalty on conflicted cells & exact bad nets' cells
        if it > 1:
            for cell, owners in occ.items():
                if len(set(owners)) > 1:
                    history[cell] = history.get(cell, 0.0) + 2.0
            for bn in exact_bad:
                for cell in net_routes[bn][2]:
                    history[cell] = history.get(cell, 0.0) + 1.0

        unrouted = []
        # On iter 1 route all; on later iters rip up ONLY conflicted nets (and route sequentially against hard occupancy!)
        if it == 1:
            rip_nets = list(nets_to_route)
        else:
            missing = {n for n in nets_to_route if n not in net_routes}
            target_set = exact_bad | missing
            rip_nets = [n for n in nets_to_route if n in target_set]

        for net in rip_nets:
            if net in net_routes:
                for c in net_routes[net][2]:
                    if c in occ and net in occ[c]:
                        occ[c].remove(net)
                del net_routes[net]

            tw, clr = _net_rule(net, rules)
            blocked_base, vblocked_base = static_cache[net]
            # Copy base static obstacles and HARD-block already-committed other nets (exact segment + via clearance!)
            blocked = [[list(col) for col in lay] for lay in blocked_base]
            vblocked = [list(col) for col in vblocked_base]
            for onet, (osegs, ovias, _) in net_routes.items():
                _, oclr = _net_rule(onet, rules)
                rc = max(clr, oclr)
                for osg in osegs:
                    li = _layer_idx(osg.layer, nl)
                    for ix, iy in _raster_seg_cells(osg.x1, osg.y1, osg.x2, osg.y2, osg.width * 0.5 + tw * 0.5 + rc, grid_mm, nx, ny):
                        blocked[li][ix][iy] = True
                    for ix, iy in _raster_seg_cells(osg.x1, osg.y1, osg.x2, osg.y2, osg.width * 0.5 + via_d * 0.5 + rc, grid_mm, nx, ny):
                        vblocked[ix][iy] = True
                for ov in ovias:
                    for l in range(nl):
                        for ix, iy in _raster_seg_cells(ov.x, ov.y, ov.x, ov.y, ov.diameter * 0.5 + tw * 0.5 + rc, grid_mm, nx, ny):
                            blocked[l][ix][iy] = True
                    for ix, iy in _raster_seg_cells(ov.x, ov.y, ov.x, ov.y, ov.diameter * 0.5 + via_d * 0.5 + rc, grid_mm, nx, ny):
                        vblocked[ix][iy] = True

            pairs = _build_mst_pairs(pads_by_net[net])
            segs_n: list[Segment] = []
            vias_n: list[Via] = []
            used_cells: set[tuple[int, int, int]] = set()
            ok_net = True
            via_cost = 6.0

            committed_segs = list(kept_segs) + [s for _, (osegs, _, _) in net_routes.items() for s in osegs]
            for p_start, p_end in pairs:
                s_cell = nearest_free_cell(p_start, blocked, tw, clr, committed_segs)
                t_cell = nearest_free_cell(p_end, blocked, tw, clr, committed_segs)
                target_layers = list(range(nl)) if p_end.layer == 0 else [t_cell[0]]
                # Route strictly to t_cell; start multi-source from {s_cell} plus already-connected tree cells
                # so every MST edge connects the new pad into the tree without premature self-termination!
                goals = {(tl, t_cell[1], t_cell[2]) for tl in target_layers}
                sources = {s_cell} | (used_cells - goals)
                if s_cell in goals:
                    continue

                pq: list[tuple[float, float, int, int, int]] = []
                g_score: dict[tuple[int, int, int], float] = {}
                came_from: dict[tuple[int, int, int], tuple[int, int, int]] = {}
                for sc in sources:
                    g_score[sc] = 0.0
                    h0 = abs(sc[1] - t_cell[1]) + abs(sc[2] - t_cell[2])
                    heapq.heappush(pq, (h0, 0.0, sc[0], sc[1], sc[2]))
                found: tuple[int, int, int] | None = None

                while pq:
                    _, g, cl, cx, cy = heapq.heappop(pq)
                    cur = (cl, cx, cy)
                    if g > g_score.get(cur, 1e18) + 1e-9:
                        continue
                    if cur in goals:
                        found = cur
                        break
                    # Planar moves
                    for dx, dy in dirs:
                        nx_i, ny_i = cx + dx, cy + dy
                        if not (0 <= nx_i < nx and 0 <= ny_i < ny):
                            continue
                        nxt = (cl, nx_i, ny_i)
                        if blocked[cl][nx_i][ny_i] and nxt not in goals:
                            continue
                        # Small bend penalty for cleaner traces
                        prev = came_from.get(cur)
                        bend = 0.0
                        if prev is not None and prev[0] == cl:
                            pdx, pdy = cx - prev[1], cy - prev[2]
                            if (pdx, pdy) != (dx, dy):
                                bend = 0.15
                        cong = len(set(occ.get(nxt, ())))
                        hist = history.get(nxt, 0.0)
                        step_cost = 1.0 + bend + (3.0 + hist * 2.0) * cong * (1.0 + it * 0.25)
                        if nxt in used_cells:
                            step_cost = 0.2
                        ng = g + step_cost
                        if ng < g_score.get(nxt, 1e18):
                            g_score[nxt] = ng
                            came_from[nxt] = cur
                            hn = abs(nx_i - t_cell[1]) + abs(ny_i - t_cell[2])
                            heapq.heappush(pq, (ng + hn, ng, cl, nx_i, ny_i))
                    # Via transitions
                    if nl > 1 and not vblocked[cx][cy]:
                        for tl in range(nl):
                            if tl == cl:
                                continue
                            nxt = (tl, cx, cy)
                            if blocked[tl][cx][cy] and nxt not in goals:
                                continue
                            cong = len(set(occ.get(nxt, ())))
                            hist = history.get(nxt, 0.0)
                            ng = g + via_cost + (4.0 + hist * 2.0) * cong
                            if ng < g_score.get(nxt, 1e18):
                                g_score[nxt] = ng
                                came_from[nxt] = cur
                                hn = abs(cx - t_cell[1]) + abs(cy - t_cell[2])
                                heapq.heappush(pq, (ng + hn, ng, tl, cx, cy))

                if found is None:
                    ok_net = False
                    break

                # Reconstruct path
                path: list[tuple[int, int, int]] = []
                node: tuple[int, int, int] | None = found
                while node is not None:
                    path.append(node)
                    node = came_from.get(node)
                path.reverse()

                # Stub from exact pad center ONLY when the path began at s_cell (not an existing tree cell)
                sl, sx, sy = path[0]
                if path[0] == s_cell and math.hypot(p_start.cx - sx * grid_mm, p_start.cy - sy * grid_mm) > 1e-4:
                    segs_n.append(Segment(net, _idx_to_layer(sl, nl), p_start.cx, p_start.cy, sx * grid_mm, sy * grid_mm, tw))
                for a, b in zip(path, path[1:]):
                    if a[0] != b[0]:
                        vias_n.append(Via(net, a[1] * grid_mm, a[2] * grid_mm, via_d, via_drill))
                    else:
                        segs_n.append(
                            Segment(
                                net,
                                _idx_to_layer(a[0], nl),
                                a[1] * grid_mm,
                                a[2] * grid_mm,
                                b[1] * grid_mm,
                                b[2] * grid_mm,
                                tw,
                            )
                        )
                fl, fx, fy = path[-1]
                if math.hypot(p_end.cx - fx * grid_mm, p_end.cy - fy * grid_mm) > 1e-4:
                    segs_n.append(Segment(net, _idx_to_layer(fl, nl), fx * grid_mm, fy * grid_mm, p_end.cx, p_end.cy, tw))

                for cell in path:
                    used_cells.add(cell)
                    occ.setdefault(cell, []).append(net)

            if ok_net:
                uniq_vias = list({(round(v.x, 4), round(v.y, 4)): v for v in vias_n}.values())
                net_routes[net] = (_merge_collinear(segs_n), uniq_vias, list(used_cells))
            else:
                unrouted.append(net)

        # Rotate net order on next iteration if any net couldn't route cleanly with hard sequential blocking
        if unrouted:
            nets_to_route = list(unrouted) + [n for n in nets_to_route if n not in unrouted]
            # Rip up everything on deadlock so a different priority order succeeds cleanly
            if it % 2 == 0:
                net_routes.clear()
                unrouted = list(nets_to_route)

        exact_bad = _find_exact_conflicts(net_routes, rules)
        conflicts = len(exact_bad)
        if conflicts == 0 and not unrouted:
            break

    new_segs = [s for n in sorted(net_routes) for s in net_routes[n][0]]
    new_vias = [v for n in sorted(net_routes) for v in net_routes[n][1]]
    all_segs = kept_segs + new_segs
    all_vias = kept_vias + new_vias
    total_frozen_baseline = len(frozen_segments or [])
    frozen_ratio = (len(kept_segs) / total_frozen_baseline) if total_frozen_baseline > 0 else 0.0

    return {
        "ok": (conflicts == 0 and len(unrouted) == 0),
        "iterations": iters_used,
        "conflicts": conflicts,
        "unrouted_nets": unrouted,
        "routed_nets": sorted(net_routes.keys()),
        "kept_frozen_segments": len(kept_segs),
        "kept_frozen_vias": len(kept_vias),
        "new_segments": len(new_segs),
        "new_vias": len(new_vias),
        "frozen_segment_ratio": round(frozen_ratio, 4),
        "route_elapsed_ms": round((time.perf_counter() - t_start) * 1000.0, 2),
        "segments": all_segs,
        "vias": all_vias,
    }
