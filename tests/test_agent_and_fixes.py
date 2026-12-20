import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from lceda_flow import agent_loop
from lceda_flow.audit import audit_cpl_xlsx, audit_gerber_zip, run_four_way_audit
from lceda_flow.lcsc_gate import run_stock_and_param_gate
from lceda_flow.router import PadRect, route_board
from lceda_flow.session import LcedaSession, find_lceda_bin
from lceda_flow.spec import validate_spec


def _make_minimal_xlsx(path: Path, rows: list[list[str]]) -> None:
    """Create a tiny valid .xlsx using inline strings (pure stdlib)."""
    body_rows = []
    for ri, row in enumerate(rows, 1):
        cells = []
        for ci, val in enumerate(row):
            col = chr(ord("A") + ci)
            cells.append(f'<c r="{col}{ri}" t="inlineStr"><is><t>{val}</t></is></c>')
        body_rows.append(f'<row r="{ri}">{"".join(cells)}</row>')
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(body_rows)}</sheetData></worksheet>'
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)


class TestAgentAndFixes(unittest.TestCase):
    def test_agent_loop_self_repairs_cc_pulldown_and_out_of_stock(self) -> None:
        cache = {
            "C2765186": {"lcsc": "C2765186", "model": "TYPE-C-16PIN", "stock": 5000, "moq": 1, "texts": ["USB-C"]},
            "C1525": {"lcsc": "C1525", "model": "OUT-OF-STOCK-CAP", "stock": 0, "moq": 1, "texts": ["100nF"]},
            "C307331": {"lcsc": "C307331", "model": "CL05B104KB54PNC", "stock": 80000, "moq": 1, "texts": ["100nF"]},
            "C25905": {"lcsc": "C25905", "model": "0402WGF5101TCE", "stock": 90000, "moq": 1, "texts": ["Resistance=5.1kΩ"]},
        }
        round1_bad_cc = {
            "project_name": "AgentUSBC",
            "board": {"width_mm": 30, "height_mm": 20, "layers": 2},
            "ground_ports": ["GND"],
            "erc_checks": {"require_usbc_cc_pulldown": True},
            "components": [
                {"ref": "J1", "lcsc": "C2765186", "pcb": {"x_mm": 6, "y_mm": 10}, "pins": {"A5": "CC1", "B5": "CC2", "A1": "GND"}},
            ],
        }
        round2_oos = json.loads(json.dumps(round1_bad_cc))
        round2_oos["components"].extend([
            {"ref": "R1", "lcsc": "C25905", "expected_value": "5.1k", "pcb": {"x_mm": 14, "y_mm": 7}, "pins": {"1": "CC1", "2": "GND"}},
            {"ref": "R2", "lcsc": "C25905", "expected_value": "5.1k", "pcb": {"x_mm": 14, "y_mm": 13}, "pins": {"1": "CC2", "2": "GND"}},
            {"ref": "C1", "lcsc": "C1525", "expected_value": "100nF", "pcb": {"x_mm": 20, "y_mm": 10}, "pins": {"1": "CC1", "2": "GND"}},
        ])
        round3_fixed = json.loads(json.dumps(round2_oos))
        round3_fixed["components"][-1]["lcsc"] = "C307331"

        replies = [
            json.dumps(round1_bad_cc),
            f"```json\n{json.dumps(round2_oos)}\n```",
            json.dumps(round3_fixed),
        ]
        captured_feedback: list[str] = []

        def fake_chat(messages: list[dict[str, str]], **_: object) -> str:
            if len(messages) > 2:
                captured_feedback.append(messages[-1]["content"])
            return replies.pop(0)

        with tempfile.TemporaryDirectory() as td:
            cp = Path(td) / "cache.json"
            cp.write_text(json.dumps(cache), encoding="utf-8")
            out_spec = Path(td) / "repaired_spec.json"
            with mock.patch.object(agent_loop, "call_openai_compatible_chat", side_effect=fake_chat):
                res = agent_loop.run_agent_loop(
                    prompt="USB-C board with CC pulldowns and 100nF cap",
                    out_spec_path=out_spec,
                    max_rounds=3,
                    offline=True,
                    cache_path=cp,
                )
            self.assertTrue(res["ok"])
            self.assertEqual(res["rounds"], 3)
            self.assertTrue(out_spec.is_file())
            self.assertIn("USBC_CC_PULLDOWN_MISSING", captured_feedback[0])
            self.assertIn("LCSC_OUT_OF_STOCK", captured_feedback[1])
            self.assertFalse(res["history"][0]["ok"])
            self.assertFalse(res["history"][1]["ok"])
            self.assertTrue(res["history"][2]["ok"])

    def test_gerber_drl_dedup_subset_via_file(self) -> None:
        pth_drl = (
            "M48\nMETRIC,TZ\n;FILE_FORMAT=3:4\nT1C0.300\n%\nT1\n"
            "X16.99999Y11.8\nX23.8Y9.60001\nX9.67505Y16.32494G85X8.97505Y16.32494\nM30\n"
        )
        via_drl = (
            "M48\nMETRIC,TZ\n;FILE_FORMAT=3:4\nT1C0.300\n%\nT1\n"
            "X16.99999Y11.8\nX23.8Y9.60001\nM30\n"
        )
        npth_drl = (
            "M48\nMETRIC,TZ\n;FILE_FORMAT=3:4\nT1C0.650\n%\nT1\n"
            "X8.80494Y14.88989\nX8.80494Y9.10986\nM30\n"
        )
        with tempfile.TemporaryDirectory() as td:
            gp = Path(td) / "Gerber_LCEDA_Dedup.zip"
            with zipfile.ZipFile(gp, "w") as zf:
                zf.writestr("top.GTL", "G04 ok*\nM02*\n")
                zf.writestr("bot.GBL", "G04 ok*\nM02*\n")
                zf.writestr("out.GKO", "G04 ok*\nM02*\n")
                zf.writestr("Drill_PTH_Through.DRL", pth_drl)
                zf.writestr("Drill_PTH_Through_Via.DRL", via_drl)
                zf.writestr("Drill_NPTH_Through.DRL", npth_drl)
            res = audit_gerber_zip(gp, [])
            self.assertTrue(res["ok"])
            self.assertEqual(res["total_drills"], 5)
            self.assertEqual(res["raw_drill_hits"], 7)
            self.assertEqual(res["keepout_hits"], [])
            by_file = {item["file"]: item for item in res["drill_files"]}
            self.assertTrue(by_file["Drill_PTH_Through_Via.DRL"]["is_subset"])
            self.assertFalse(by_file["Drill_PTH_Through.DRL"]["is_subset"])

    def test_four_way_audit_ratline_failure_and_cpl_checks(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pdir = Path(td)
            mfg = pdir / "manufacturing"
            mfg.mkdir()
            cache = pdir / "cache.json"
            cache.write_text(
                json.dumps({"C25744": {"lcsc": "C25744", "model": "10k", "stock": 1000, "moq": 1, "texts": ["10kΩ"]}}),
                encoding="utf-8",
            )
            _make_minimal_xlsx(mfg / "BOM_LCEDA_Demo.xlsx", [["Designator", "Supplier Part"], ["R1", "C25744"]])
            with zipfile.ZipFile(mfg / "Gerber_LCEDA_Demo.zip", "w") as zf:
                zf.writestr("top.GTL", "x")
                zf.writestr("bot.GBL", "x")
                zf.writestr("out.GKO", "x")
                zf.writestr("Drill_PTH_Through.DRL", "M48\nMETRIC,TZ\n;FILE_FORMAT=3:4\nT1C0.3\n%\nT1\nX0050000Y0070000\nM30\n")

            spec = {"project_name": "Demo", "board": {"keepout_zones": []}}

            # ratline_count > 0 must fail cold-start DRC gate
            bad_drc = run_four_way_audit(
                spec,
                pdir,
                {"cold_start": True, "sch_errors": 0, "pcb_errors": 0, "ratline_count": 2},
                cache,
                offline=True,
            )
            self.assertFalse(bad_drc["ok"])
            self.assertIn("COLD_START_DRC_FAILED", {i["code"] for i in bad_drc["issues"]})

            # Missing CPL is warning-only by default, error when require_cpl=True
            miss_warn = run_four_way_audit(
                spec,
                pdir,
                {"cold_start": True, "sch_errors": 0, "pcb_errors": 0, "ratline_count": 0},
                cache,
                offline=True,
            )
            self.assertTrue(miss_warn["ok"])
            self.assertFalse(miss_warn["cpl"]["exists"])
            self.assertEqual(miss_warn["cpl"]["issues"][0]["severity"], "warning")

            miss_err = run_four_way_audit(
                spec,
                pdir,
                {"cold_start": True, "sch_errors": 0, "pcb_errors": 0, "ratline_count": 0},
                cache,
                offline=True,
                require_cpl=True,
            )
            self.assertFalse(miss_err["ok"])
            self.assertEqual(miss_err["cpl"]["issues"][0]["code"], "MISSING_CPL")

            # Existing empty CPL must fail even when require_cpl=False
            cpl_path = mfg / "CPL_LCEDA_Demo.xlsx"
            _make_minimal_xlsx(cpl_path, [["Designator", "Mid X", "Mid Y", "SMD"]])
            self.assertFalse(audit_cpl_xlsx(cpl_path, required=False)["ok"])

            # Existing valid CPL passes with exact SMD/THT counts
            _make_minimal_xlsx(
                cpl_path,
                [
                    ["Designator", "Mid X", "Mid Y", "SMD"],
                    ["R1", "5mm", "7mm", "Yes"],
                    ["J1", "2mm", "7mm", "No"],
                ],
            )
            cpl_ok = audit_cpl_xlsx(cpl_path, required=True)
            self.assertTrue(cpl_ok["ok"])
            self.assertEqual(cpl_ok["rows"], 2)
            self.assertEqual(cpl_ok["smd_count"], 1)
            self.assertEqual(cpl_ok["tht_count"], 1)

    def test_lcsc_moq_warning_non_blocking(self) -> None:
        cache = {
            "C25744": {"lcsc": "C25744", "model": "0402WGF1002TCE", "stock": 50000, "moq": 50, "texts": ["Resistance=10kΩ"]},
            "C25905": {"lcsc": "C25905", "model": "0402WGF5101TCE", "stock": 50000, "moq": 2, "texts": ["Resistance=5.1kΩ"]},
        }
        with tempfile.TemporaryDirectory() as td:
            cp = Path(td) / "cache.json"
            cp.write_text(json.dumps(cache), encoding="utf-8")
            spec = {
                "components": [
                    {"ref": "R1", "lcsc": "C25744", "expected_value": "10kΩ", "min_stock": 10},
                    {"ref": "R2", "lcsc": "C25905", "expected_value": "5.1kΩ", "min_stock": 10},
                    {"ref": "R3", "lcsc": "C25905", "expected_value": "5.1kΩ", "min_stock": 10},
                ]
            }
            res = run_stock_and_param_gate(spec, cache_path=cp, offline=True)
            self.assertTrue(res["ok"])
            moq_issues = [i for i in res["issues"] if i["code"] == "LCSC_MOQ_EXCEEDS_QTY"]
            self.assertEqual(len(moq_issues), 1)
            self.assertEqual(moq_issues[0]["lcsc"], "C25744")
            self.assertEqual(moq_issues[0]["severity"], "warning")
            r1_report = next(p for p in res["parts"] if p["lcsc"] == "C25744")
            self.assertTrue(any("MOQ=50" in n for n in r1_report["notes"]))

    def test_lceda_pro_bin_env_and_no_hardcoded_path(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fake_bin = Path(td) / "lceda-pro"
            fake_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"LCEDA_PRO_BIN": str(fake_bin)}, clear=False):
                self.assertEqual(find_lceda_bin(), str(fake_bin))

        session_src = Path(__file__).resolve().parent.parent / "lceda_flow" / "session.py"
        self.assertNotIn("/mnt/linux113", session_src.read_text(encoding="utf-8"))

        # Verify _cleanup_stale_sockets handles missing pgrep safely without error
        sess = LcedaSession.__new__(LcedaSession)
        with mock.patch("lceda_flow.session.os.name", "posix"), mock.patch(
            "lceda_flow.session.subprocess.run", side_effect=FileNotFoundError("pgrep missing")
        ):
            sess._cleanup_stale_sockets()

    def test_router_elapsed_ms_and_four_layer_warning(self) -> None:
        pads = [
            PadRect("R1", "1", "SIG", 1, 2.0, 4.0, 0.8, 0.8),
            PadRect("R2", "1", "SIG", 1, 8.0, 4.0, 0.8, 0.8),
        ]
        rules = {"default_track_width_mm": 0.25, "default_clearance_mm": 0.20, "via_diameter_mm": 0.6, "via_drill_mm": 0.3, "min_board_edge_mm": 0.5}
        res = route_board(10.0, 8.0, 2, pads, [], rules, grid_mm=0.5)
        self.assertTrue(res["ok"])
        self.assertIn("route_elapsed_ms", res)
        self.assertIsInstance(res["route_elapsed_ms"], float)
        self.assertGreaterEqual(res["route_elapsed_ms"], 0.0)

        spec_4l = {
            "project_name": "FourLayerPreview",
            "board": {"width_mm": 20, "height_mm": 15, "layers": 4},
            "components": [
                {"ref": "R1", "lcsc": "C25744", "pcb": {"x_mm": 5, "y_mm": 5}, "pins": {"1": "A", "2": "GND"}},
                {"ref": "R2", "lcsc": "C25744", "pcb": {"x_mm": 15, "y_mm": 5}, "pins": {"1": "A", "2": "GND"}},
            ],
        }
        issues = validate_spec(spec_4l)
        warns = [i for i in issues if i["code"] == "FOUR_LAYER_TEMPLATE_PREVIEW"]
        self.assertEqual(len(warns), 1)
        self.assertEqual(warns[0]["severity"], "warning")
        self.assertEqual([i for i in issues if i["severity"] == "error"], [])


if __name__ == "__main__":
    unittest.main()
