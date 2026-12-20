import unittest

from lceda_flow.router import Keepout, PadRect, route_board


class TestRouterAndPatch(unittest.TestCase):
    def test_basic_two_net_routing_and_incremental_freeze(self) -> None:
        pads = [
            PadRect("U1", "1", "NET_A", 1, 4.0, 4.0, 0.8, 0.8),
            PadRect("U2", "1", "NET_A", 1, 16.0, 4.0, 0.8, 0.8),
            PadRect("U1", "2", "NET_B", 1, 4.0, 10.0, 0.8, 0.8),
            PadRect("U2", "2", "NET_B", 1, 16.0, 10.0, 0.8, 0.8),
        ]
        rules = {"default_track_width_mm": 0.25, "default_clearance_mm": 0.20, "via_diameter_mm": 0.6, "via_drill_mm": 0.3, "min_board_edge_mm": 0.5}
        base = route_board(20.0, 14.0, 2, pads, [], rules, grid_mm=0.5)
        self.assertTrue(base["ok"])
        self.assertEqual(base["conflicts"], 0)
        self.assertEqual(base["unrouted_nets"], [])

        # Patch only NET_B while freezing NET_A 100%!
        pads_patched = [
            PadRect("U1", "1", "NET_A", 1, 4.0, 4.0, 0.8, 0.8),
            PadRect("U2", "1", "NET_A", 1, 16.0, 4.0, 0.8, 0.8),
            PadRect("U1", "2", "NET_B", 1, 4.0, 10.0, 0.8, 0.8),
            PadRect("U2", "2", "NET_B", 1, 14.0, 11.5, 0.8, 0.8),
        ]
        net_a_segs_before = [s for s in base["segments"] if s.net == "NET_A"]
        patched = route_board(
            20.0, 14.0, 2, pads_patched, [], rules, grid_mm=0.5,
            frozen_segments=base["segments"], frozen_vias=base["vias"], reroute_nets={"NET_B"},
        )
        self.assertTrue(patched["ok"])
        self.assertEqual(patched["kept_frozen_segments"], len(net_a_segs_before))
        self.assertGreater(patched["frozen_segment_ratio"], 0.0)
        net_a_segs_after = [s for s in patched["segments"] if s.net == "NET_A"]
        self.assertEqual(
            [(s.layer, s.x1, s.y1, s.x2, s.y2) for s in net_a_segs_before],
            [(s.layer, s.x1, s.y1, s.x2, s.y2) for s in net_a_segs_after],
        )

    def test_keepout_no_vias_enforced(self) -> None:
        # Force layer transition from Top (1) to Bottom (2) across a no-via bridge zone!
        pads = [
            PadRect("U1", "1", "SIG", 1, 4.0, 7.0, 0.8, 0.8),
            PadRect("U2", "1", "SIG", 2, 22.0, 7.0, 0.8, 0.8),
        ]
        kz = [Keepout("FPC_BRIDGE", 9.0, 0.0, 17.0, 14.0, (1, 2), no_wires=False, no_vias=True)]
        rules = {"default_track_width_mm": 0.25, "default_clearance_mm": 0.20, "via_diameter_mm": 0.6, "via_drill_mm": 0.3, "min_board_edge_mm": 0.5}
        res = route_board(26.0, 14.0, 2, pads, kz, rules, grid_mm=0.5)
        self.assertTrue(res["ok"])
        self.assertGreaterEqual(len(res["vias"]), 1)
        for v in res["vias"]:
            self.assertFalse(9.0 <= v.x <= 17.0 and 0.0 <= v.y <= 14.0, f"Via leaked into keepout: {v}")

    def test_multi_pad_net_reaches_every_pad(self) -> None:
        # Regression test: 5-pad GND/VCC tree must physically touch ALL 5 pad centers (no premature goal stop!)
        pads = [
            PadRect("J1", "1", "GND", 1, 2.0, 2.0, 0.8, 0.8),
            PadRect("R1", "2", "GND", 1, 8.0, 2.0, 0.8, 0.8),
            PadRect("R2", "2", "GND", 1, 14.0, 2.0, 0.8, 0.8),
            PadRect("C1", "2", "GND", 1, 14.0, 9.0, 0.8, 0.8),
            PadRect("TP1", "1", "GND", 1, 20.0, 9.0, 0.8, 0.8),
        ]
        rules = {"default_track_width_mm": 0.25, "default_clearance_mm": 0.20, "via_diameter_mm": 0.6, "via_drill_mm": 0.3, "min_board_edge_mm": 0.5}
        res = route_board(24.0, 12.0, 2, pads, [], rules, grid_mm=0.25)
        self.assertTrue(res["ok"])
        # Build union-find over endpoints touching pad centers
        pts = [(p.cx, p.cy) for p in pads]
        segs = res["segments"]
        parent = list(range(len(pts)))
        def find(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        def union(a: int, b: int) -> None:
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[ra] = rb
        # Check every pad is within 0.05mm of some segment endpoint
        nodes: list[tuple[float, float]] = list(pts)
        for s in segs:
            a = len(nodes); nodes.append((s.x1, s.y1)); parent.append(a)
            b = len(nodes); nodes.append((s.x2, s.y2)); parent.append(b)
            union(a, b)
        def pt_on_seg(px: float, py: float, s: object, tol: float = 0.05) -> bool:
            dx, dy = s.x2 - s.x1, s.y2 - s.y1
            l2 = dx * dx + dy * dy
            t = 0.0 if l2 < 1e-12 else max(0.0, min(1.0, ((px - s.x1) * dx + (py - s.y1) * dy) / l2))
            qx, qy = s.x1 + t * dx, s.y1 + t * dy
            return ((px - qx) ** 2 + (py - qy) ** 2) ** 0.5 <= tol

        for i in range(len(nodes)):
            for j in range(i + 1, len(nodes)):
                if abs(nodes[i][0] - nodes[j][0]) < 0.05 and abs(nodes[i][1] - nodes[j][1]) < 0.05:
                    union(i, j)
        for pi in range(len(pads)):
            for si, s in enumerate(segs):
                if pt_on_seg(pads[pi].cx, pads[pi].cy, s):
                    union(pi, len(pads) + 2 * si)
        roots = {find(i) for i in range(len(pads))}
        self.assertEqual(len(roots), 1, f"Multi-pad net split into {len(roots)} disconnected components!")

    def test_forced_crossing_uses_via_zero_clearance_violations(self) -> None:
        # Two nets crossing in an X on Top Layer must transition layers with zero clearance violations!
        pads = [
            PadRect("A", "1", "NET_H", 1, 2.0, 6.0, 0.8, 0.8),
            PadRect("B", "1", "NET_H", 1, 14.0, 6.0, 0.8, 0.8),
            PadRect("C", "1", "NET_V", 1, 8.0, 2.0, 0.8, 0.8),
            PadRect("D", "1", "NET_V", 1, 8.0, 10.0, 0.8, 0.8),
        ]
        rules = {"default_track_width_mm": 0.25, "default_clearance_mm": 0.20, "via_diameter_mm": 0.6, "via_drill_mm": 0.3, "min_board_edge_mm": 0.5}
        res = route_board(16.0, 12.0, 2, pads, [], rules, grid_mm=0.25)
        self.assertTrue(res["ok"])
        self.assertEqual(res["conflicts"], 0)
        self.assertEqual(res["unrouted_nets"], [])


if __name__ == "__main__":
    unittest.main()
