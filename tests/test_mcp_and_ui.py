"""Unit tests for pure-stdlib MCP stdio server and interactive HTML acceptance report."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lceda_flow import cli, mcp_server, ui_report


class TestMcpServer(unittest.TestCase):
    def test_initialize_and_notification(self) -> None:
        init_resp = mcp_server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "test"}},
            }
        )
        assert init_resp is not None
        self.assertEqual(init_resp["id"], 1)
        self.assertEqual(init_resp["result"]["protocolVersion"], "2024-11-05")
        self.assertIn("tools", init_resp["result"]["capabilities"])
        self.assertEqual(init_resp["result"]["serverInfo"]["name"], "lceda-native-flow")

        # Notification must produce no response
        notif_resp = mcp_server.handle_request(
            {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}
        )
        self.assertIsNone(notif_resp)

    def test_tools_list_exposes_all_six_tools(self) -> None:
        resp = mcp_server.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        assert resp is not None
        names = [t["name"] for t in resp["result"]["tools"]]
        self.assertEqual(
            names,
            [
                "lceda_doctor",
                "lceda_list_cases",
                "lceda_preflight",
                "lceda_audit",
                "lceda_build",
                "lceda_patch",
            ],
        )

    def test_list_cases_and_preflight_offline(self) -> None:
        list_resp = mcp_server.handle_request(
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "lceda_list_cases", "arguments": {}}}
        )
        assert list_resp is not None
        self.assertFalse(list_resp["result"]["isError"])
        list_payload = json.loads(list_resp["result"]["content"][0]["text"])
        self.assertTrue(list_payload["ok"])
        self.assertGreaterEqual(len(list_payload["specs"]), 4)

        cache = str(ROOT / "cases" / "lcsc_snapshot_cache.json")
        bad_resp = mcp_server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "lceda_preflight",
                    "arguments": {
                        "spec_path": str(ROOT / "cases/case1_usbc_ldo_power/bad_spec.json"),
                        "cache_path": cache,
                        "offline": True,
                    },
                },
            }
        )
        assert bad_resp is not None
        self.assertFalse(bad_resp["result"]["isError"])
        bad_payload = json.loads(bad_resp["result"]["content"][0]["text"])
        self.assertFalse(bad_payload["ok"])
        codes = {i["code"] for i in bad_payload["spec_issues"] + bad_payload["lcsc_gate"]["issues"]}
        self.assertIn("LCSC_OUT_OF_STOCK", codes)
        self.assertIn("LCSC_VALUE_MISMATCH", codes)
        self.assertIn("USBC_CC_PULLDOWN_MISSING", codes)

        ok_resp = mcp_server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "lceda_preflight",
                    "arguments": {
                        "spec_path": str(ROOT / "cases/case1_usbc_ldo_power/spec.json"),
                        "cache_path": cache,
                        "offline": True,
                    },
                },
            }
        )
        assert ok_resp is not None
        ok_payload = json.loads(ok_resp["result"]["content"][0]["text"])
        self.assertTrue(ok_payload["ok"])

    def test_stdio_loop_and_error_handling(self) -> None:
        in_buf = io.StringIO(
            "\n".join(
                [
                    json.dumps({"jsonrpc": "2.0", "id": 10, "method": "ping"}),
                    "not-valid-json",
                    json.dumps({"jsonrpc": "2.0", "id": 11, "method": "unknown/method"}),
                    json.dumps({"jsonrpc": "2.0", "id": 12, "method": "tools/call", "params": {"name": "no_such_tool"}}),
                ]
            )
            + "\n"
        )
        out_buf = io.StringIO()
        rc = mcp_server.serve_stdio(in_stream=in_buf, out_stream=out_buf)
        self.assertEqual(rc, 0)
        lines = [json.loads(x) for x in out_buf.getvalue().splitlines() if x.strip()]
        self.assertEqual(len(lines), 4)
        self.assertEqual(lines[0]["result"], {})
        self.assertEqual(lines[1]["error"]["code"], -32700)
        self.assertEqual(lines[2]["error"]["code"], -32601)
        self.assertEqual(lines[3]["error"]["code"], -32602)

    def test_stdio_subprocess_entrypoint(self) -> None:
        req = "\n".join(
            [
                json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}}),
                json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
                json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
            ]
        ) + "\n"
        proc = subprocess.run(
            [sys.executable, "-m", "lceda_flow.mcp_server"],
            input=req,
            text=True,
            capture_output=True,
            cwd=str(ROOT),
            timeout=15,
            check=True,
        )
        out_lines = [json.loads(x) for x in proc.stdout.splitlines() if x.strip()]
        self.assertEqual(len(out_lines), 2)
        self.assertEqual(out_lines[0]["id"], 1)
        self.assertEqual(len(out_lines[1]["result"]["tools"]), 6)

    def test_audit_tool_on_case3_if_present(self) -> None:
        c3_dir = ROOT / "out" / "cases" / "case3_fpc_keepout_bridge"
        if not c3_dir.is_dir():
            self.skipTest("out/cases/case3_fpc_keepout_bridge not built")
        resp = mcp_server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 20,
                "method": "tools/call",
                "params": {
                    "name": "lceda_audit",
                    "arguments": {
                        "spec_path": str(ROOT / "cases/case3_fpc_keepout_bridge/spec.json"),
                        "project_dir": str(c3_dir),
                        "cache_path": str(ROOT / "cases/lcsc_snapshot_cache.json"),
                        "offline": True,
                    },
                },
            }
        )
        assert resp is not None
        payload = json.loads(resp["result"]["content"][0]["text"])
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["gerber"]["keepout_hits"], [])


class TestUiReportAndCli(unittest.TestCase):
    def test_generate_report_from_synthetic_summary(self) -> None:
        sample = [
            {
                "case": "case1_bad_intercept",
                "ok": True,
                "codes": ["LCSC_OUT_OF_STOCK", "USBC_CC_PULLDOWN_MISSING"],
            },
            {
                "case": "case2_v2_patch",
                "ok": True,
                "report": {
                    "ok": True,
                    "elapsed_s": 12.3,
                    "project_name": "DemoBoard",
                    "eprj3_path": "/secret/home/user/DemoBoard.eprj3",
                    "schematic": {"placed": 4, "wired_pins": 10, "nc_pins": 0, "sch_drc_count": 0},
                    "pcb": {
                        "route": {
                            "iterations": 1,
                            "conflicts": 0,
                            "routed_nets": ["3V3", "VSENSE"],
                            "kept_frozen_segments": 28,
                            "new_segments": 6,
                            "new_vias": 0,
                            "frozen_segment_ratio": 0.7778,
                        }
                    },
                    "cold_start": {"cold_start": True, "sch_errors": 0, "pcb_errors": 0, "ratline_count": 0},
                    "artifacts": {"gerber": "/secret/home/user/Gerber_LCEDA_DemoBoard.zip"},
                    "audit": {
                        "ok": True,
                        "foreign_gerber_zips": [],
                        "gerber": {"ok": True, "total_drills": 4, "keepout_hits": [], "layers": {"top_copper": {"file": "a.GTL", "bytes": 1234}}},
                        "bom": {"ok": True, "rows": 5, "lcsc_count": 5, "leaked_excluded": []},
                        "issues": [],
                    },
                },
            },
        ]
        with tempfile.TemporaryDirectory() as td:
            in_json = Path(td) / "SUMMARY.json"
            out_html = Path(td) / "report.html"
            in_json.write_text(json.dumps(sample), encoding="utf-8")

            res = ui_report.generate_acceptance_report_html(in_json, out_html, title="Test Report")
            self.assertTrue(res["ok"])
            self.assertEqual(res["cases"], 2)
            self.assertEqual(res["passed"], 2)
            text = out_html.read_text(encoding="utf-8")
            self.assertIn("Test Report", text)
            self.assertIn("77.8%", text)
            self.assertIn("USBC_CC_PULLDOWN_MISSING", text)
            self.assertNotIn("https://", text)
            self.assertNotIn("http://cdn", text)
            self.assertNotIn("/secret/home/user", text)

    def test_cli_report_and_summary_flag(self) -> None:
        summary_json = ROOT / "out" / "cases" / "SUMMARY.json"
        if not summary_json.is_file():
            self.skipTest("out/cases/SUMMARY.json missing")
        with tempfile.TemporaryDirectory() as td:
            out_html = Path(td) / "report.html"
            out_buf = io.StringIO()
            old_stdout = sys.stdout
            try:
                sys.stdout = out_buf
                rc = cli.main(["report", "--summary-json", str(summary_json), "--out", str(out_html)])
            finally:
                sys.stdout = old_stdout
            self.assertEqual(rc, 0)
            payload = json.loads(out_buf.getvalue())
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["cases"], 5)
            self.assertEqual(payload["passed"], 5)
            self.assertTrue(out_html.is_file())
            html_txt = out_html.read_text(encoding="utf-8")
            self.assertIn("Case3_FPC_Keepout_Bridge", html_txt)
            self.assertNotIn("/home/zhuqs", html_txt)

            # Check --summary flag does not output JSON
            out_buf2 = io.StringIO()
            try:
                sys.stdout = out_buf2
                rc2 = cli.main(
                    [
                        "preflight",
                        str(ROOT / "cases/case1_usbc_ldo_power/spec.json"),
                        "--cache",
                        str(ROOT / "cases/lcsc_snapshot_cache.json"),
                        "--offline",
                        "--summary",
                    ]
                )
            finally:
                sys.stdout = old_stdout
            self.assertEqual(rc2, 0)
            self.assertTrue(out_buf2.getvalue().startswith("[PASS] preflight"))


if __name__ == "__main__":
    unittest.main()
