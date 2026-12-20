"""Zero-dependency pure-Python multi-layer A* / PathFinder negotiated router + surgical incremental patcher."""

from __future__ import annotations

import heapq
import math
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

    def nearest_free_cell(pad: PadRect, blocked: list[list[list[bool]]]) -> tuple[int, int, int]:
        li = _layer_idx(pad.layer, nl) if pad.layer != 0 else 0
        ix = max(0, min(nx - 1, round(pad.cx / grid_mm)))
        iy = max(0, min(ny - 1, round(pad.cy / grid_mm)))
        if not blocked[li][ix][iy]:
            return (li, ix, iy)
        for rad in range(1, 5):
            for dx in range(-rad, rad + 1):
                for dy in range(-rad, rad + 1):
                    tx, ty = ix + dx, iy + dy
                    if 0 <= tx < nx and 0 <= ty < ny and not blocked[li][tx][ty]:
                        return (li, tx, ty)
        return (li, ix, iy)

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
        # Build occupancy from current active net_routes
        occ: dict[tuple[int, int, int], list[str]] = {}
        for n, (_, _, cells) in net_routes.items():
            for c in cells:
                occ.setdefault(c, []).append(n)

        conflicts = sum(1 for owners in occ.values() if len(set(owners)) > 1)
        if it > 1 and conflicts == 0 and not unrouted:
            break

        # Update history penalty on conflicted cells
        if it > 1:
            for cell, owners in occ.items():
                if len(set(owners)) > 1:
                    history[cell] = history.get(cell, 0.0) + 1.5

        unrouted = []
        # On iter 1 route all; on later iters rip up only conflicted or unrouted nets
        if it == 1:
            rip_nets = list(nets_to_route)
        else:
            bad = {n for owners in occ.values() if len(set(owners)) > 1 for n in owners}
            missing = [n for n in nets_to_route if n not in net_routes]
            rip_nets = sorted(bad | set(missing))

        for net in rip_nets:
            if net in net_routes:
                for c in net_routes[net][2]:
                    if c in occ and net in occ[c]:
                        occ[c].remove(net)
                del net_routes[net]

            tw, clr = _net_rule(net, rules)
            blocked, vblocked = static_cache[net]
            pairs = _build_mst_pairs(pads_by_net[net])
            segs_n: list[Segment] = []
            vias_n: list[Via] = []
            used_cells: set[tuple[int, int, int]] = set()
            ok_net = True
            via_cost = 6.0

            for p_start, p_end in pairs:
                s_cell = nearest_free_cell(p_start, blocked)
                t_cell = nearest_free_cell(p_end, blocked)
                target_layers = list(range(nl)) if p_end.layer == 0 else [t_cell[0]]
                # Also allow connecting to any already-routed cell of the same net (avoids isolated islands!)
                goals = {(tl, t_cell[1], t_cell[2]) for tl in target_layers} | used_cells
                # Remove exact start from extra goals only if start != t_cell
                if s_cell in used_cells and len(goals) > 1:
                    goals.discard(s_cell)

                pq: list[tuple[float, float, int, int, int]] = []
                g_score: dict[tuple[int, int, int], float] = {s_cell: 0.0}
                came_from: dict[tuple[int, int, int], tuple[int, int, int]] = {}
                h0 = abs(s_cell[1] - t_cell[1]) + abs(s_cell[2] - t_cell[2])
                heapq.heappush(pq, (h0, 0.0, s_cell[0], s_cell[1], s_cell[2]))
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

                # Stub from exact pad center to start grid cell, then grid segments, then exact end pad center
                sl, sx, sy = path[0]
                if math.hypot(p_start.cx - sx * grid_mm, p_start.cy - sy * grid_mm) > 1e-4:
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
                if found in {(tl, t_cell[1], t_cell[2]) for tl in target_layers}:
                    if math.hypot(p_end.cx - fx * grid_mm, p_end.cy - fy * grid_mm) > 1e-4:
                        segs_n.append(Segment(net, _idx_to_layer(fl, nl), fx * grid_mm, fy * grid_mm, p_end.cx, p_end.cy, tw))

                # Inflate used cells minimally for clearance occupancy accounting
                for cell in path:
                    used_cells.add(cell)
                    occ.setdefault(cell, []).append(net)

            if ok_net:
                # Deduplicate vias at same (x, y)
                uniq_vias = list({(round(v.x, 4), round(v.y, 4)): v for v in vias_n}.values())
                net_routes[net] = (_merge_collinear(segs_n), uniq_vias, list(used_cells))
            else:
                unrouted.append(net)

        # Recheck conflict count at end of iteration
        occ_chk: dict[tuple[int, int, int], set[str]] = {}
        for n, (_, _, cells) in net_routes.items():
            for c in cells:
                occ_chk.setdefault(c, set()).add(n)
        conflicts = sum(1 for owners in occ_chk.values() if len(owners) > 1)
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
        "segments": all_segs,
        "vias": all_vias,
    }
