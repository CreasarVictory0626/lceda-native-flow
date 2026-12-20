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


if __name__ == "__main__":
    unittest.main()
