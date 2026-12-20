import json
import tempfile
import unittest
from pathlib import Path

from lceda_flow.lcsc_gate import run_stock_and_param_gate
from lceda_flow.spec import parse_farads, parse_ohms, validate_spec, value_matches


class TestSpecAndGate(unittest.TestCase):
    def test_parse_values(self) -> None:
        self.assertAlmostEqual(parse_ohms("5.1kΩ"), 5100.0)
        self.assertAlmostEqual(parse_ohms("4K7"), 4700.0)
        self.assertAlmostEqual(parse_ohms("100mR"), 0.1)
        self.assertAlmostEqual(parse_ohms("22Ω"), 22.0)
        self.assertAlmostEqual(parse_farads("100nF"), 1e-7)
        self.assertAlmostEqual(parse_farads("2.2μF"), 2.2e-6)

    def test_value_mismatch_catches_22k_vs_22r(self) -> None:
        ok, _ = value_matches("22Ω", ["0402WGF2202TCE", "Resistance=22kΩ"])
        self.assertFalse(ok)
        ok2, _ = value_matches("22kΩ", ["0402WGF2202TCE", "Resistance=22kΩ"])
        self.assertTrue(ok2)

    def test_usbc_cc_pulldown_erc(self) -> None:
        bad_spec = {
            "project_name": "BadUSBC",
            "board": {"width_mm": 25, "height_mm": 15, "layers": 2},
            "ground_ports": ["GND"],
            "erc_checks": {"require_usbc_cc_pulldown": True},
            "components": [
                {"ref": "J1", "lcsc": "C2765186", "pcb": {"x_mm": 5, "y_mm": 7.5}, "pins": {"A5": "CC1", "B5": "CC2", "A1": "GND"}},
            ],
        }
        codes = {i["code"] for i in validate_spec(bad_spec)}
        self.assertIn("USBC_CC_PULLDOWN_MISSING", codes)

        good_spec = json.loads(json.dumps(bad_spec))
        good_spec["components"].extend([
            {"ref": "R1", "lcsc": "C25905", "expected_value": "5.1k", "pcb": {"x_mm": 12, "y_mm": 5}, "pins": {"1": "CC1", "2": "GND"}},
            {"ref": "R2", "lcsc": "C25905", "expected_value": "5.1k", "pcb": {"x_mm": 12, "y_mm": 10}, "pins": {"1": "CC2", "2": "GND"}},
        ])
        errs = [i for i in validate_spec(good_spec) if i["severity"] == "error"]
        self.assertEqual(errs, [])

    def test_comp_in_keepout_blocked(self) -> None:
        spec = {
            "project_name": "KeepoutErr",
            "board": {
                "width_mm": 30, "height_mm": 15, "layers": 2,
                "keepout_zones": [{"name": "BEND", "x0_mm": 12, "y0_mm": 0, "x1_mm": 18, "y1_mm": 15, "layers": [1, 2], "no_components": True}],
            },
            "components": [{"ref": "R1", "lcsc": "C25744", "pcb": {"x_mm": 15, "y_mm": 7, "layer": 1}, "pins": {"1": "A", "2": "B"}}],
        }
        codes = {i["code"] for i in validate_spec(spec)}
        self.assertIn("COMP_IN_KEEPOUT", codes)

    def test_offline_stock_and_param_gate(self) -> None:
        cache = {
            "C999999": {"lcsc": "C999999", "model": "DEAD", "stock": 0, "moq": 1, "texts": ["DEAD"]},
            "C25744": {"lcsc": "C25744", "model": "0402WGF1002TCE", "stock": 500000, "moq": 1, "texts": ["Resistance=10kΩ"]},
        }
        with tempfile.TemporaryDirectory() as td:
            cp = Path(td) / "cache.json"
            cp.write_text(json.dumps(cache), encoding="utf-8")
            spec = {
                "components": [
                    {"ref": "R1", "lcsc": "C999999", "min_stock": 10},
                    {"ref": "R2", "lcsc": "C25744", "expected_value": "100Ω", "min_stock": 10},
                ]
            }
            res = run_stock_and_param_gate(spec, cache_path=cp, offline=True)
            self.assertFalse(res["ok"])
            codes = {i["code"] for i in res["issues"]}
            self.assertIn("LCSC_OUT_OF_STOCK", codes)
            self.assertIn("LCSC_VALUE_MISMATCH", codes)


if __name__ == "__main__":
    unittest.main()
