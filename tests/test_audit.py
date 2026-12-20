import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from lceda_flow.audit import audit_bom_xlsx, audit_gerber_zip, parse_excellon_drills, run_four_way_audit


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


class TestAudit(unittest.TestCase):
    def test_parse_excellon_metric(self) -> None:
        drl = """M48
METRIC,TZ
;FILE_FORMAT=3:4
T1C0.300
%
T1
X0050000Y0070000
X0150000Y0070000
M30
"""
        hits = parse_excellon_drills(drl)
        self.assertEqual(hits, [(5.0, 7.0), (15.0, 7.0)])

    def test_gerber_keepout_audit_detects_violation_and_pass(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            gp = Path(td) / "Gerber_LCEDA_Demo.zip"
            bad_drl = "M48\nMETRIC,TZ\n;FILE_FORMAT=3:4\nT1C0.3\n%\nT1\nX0150000Y0070000\nM30\n"
            with zipfile.ZipFile(gp, "w") as zf:
                zf.writestr("top.GTL", "G04 ok*\nM02*\n")
                zf.writestr("bot.GBL", "G04 ok*\nM02*\n")
                zf.writestr("out.GKO", "G04 ok*\nM02*\n")
                zf.writestr("drill.DRL", bad_drl)
            res = audit_gerber_zip(gp, [{"name": "BEND", "x0_mm": 12, "y0_mm": 0, "x1_mm": 18, "y1_mm": 14, "no_vias": True}])
            self.assertFalse(res["ok"])
            self.assertEqual(res["keepout_hits"][0]["count"], 1)

            good_drl = "M48\nMETRIC,TZ\n;FILE_FORMAT=3:4\nT1C0.3\n%\nT1\nX0050000Y0070000\nM30\n"
            with zipfile.ZipFile(gp, "w") as zf:
                zf.writestr("top.GTL", "G04 ok*\nM02*\n")
                zf.writestr("bot.GBL", "G04 ok*\nM02*\n")
                zf.writestr("out.GKO", "G04 ok*\nM02*\n")
                zf.writestr("drill.DRL", good_drl)
            res2 = audit_gerber_zip(gp, [{"name": "BEND", "x0_mm": 12, "y0_mm": 0, "x1_mm": 18, "y1_mm": 14, "no_vias": True}])
            self.assertTrue(res2["ok"])

    def test_bom_and_four_way_audit(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pdir = Path(td)
            mfg = pdir / "manufacturing"
            mfg.mkdir()
            cache = pdir / "cache.json"
            cache.write_text(json.dumps({"C25744": {"lcsc": "C25744", "model": "10k", "stock": 1000, "moq": 1, "texts": ["10kΩ"]}}), encoding="utf-8")

            bad_bom = mfg / "BOM_LCEDA_Demo.xlsx"
            _make_minimal_xlsx(bad_bom, [["Designator", "Supplier Part"], ["R1,TP1", "C25744"]])
            rb = audit_bom_xlsx(bad_bom, ["TP"], cache, offline=True)
            self.assertFalse(rb["ok"])
            self.assertEqual(rb["leaked_excluded"], ["TP1"])

            _make_minimal_xlsx(bad_bom, [["Designator", "Supplier Part"], ["R1,R2", "C25744"]])
            with zipfile.ZipFile(mfg / "Gerber_LCEDA_Demo.zip", "w") as zf:
                zf.writestr("top.GTL", "x")
                zf.writestr("bot.GBL", "x")
                zf.writestr("out.GKO", "x")
                zf.writestr("drill.DRL", "M48\nMETRIC,TZ\n;FILE_FORMAT=3:4\nT1C0.3\n%\nT1\nX0050000Y0070000\nM30\n")

            spec = {"project_name": "Demo", "board": {"keepout_zones": [{"name": "BEND", "x0_mm": 12, "y0_mm": 0, "x1_mm": 18, "y1_mm": 14, "no_vias": True}]}}
            fw = run_four_way_audit(spec, pdir, {"cold_start": True, "sch_errors": 0, "pcb_errors": 0}, cache, offline=True)
            self.assertTrue(fw["ok"])


if __name__ == "__main__":
    unittest.main()
