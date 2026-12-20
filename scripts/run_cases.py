#!/usr/bin/env python3
"""Run all 3 reproducible contest test cases end-to-end against native lceda-pro CLI."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lceda_flow.cli import _run_build_pipeline
from lceda_flow.lcsc_gate import run_stock_and_param_gate
from lceda_flow.spec import load_spec, validate_spec


def main() -> int:
    out_root = ROOT / "out" / "cases"
    out_root.mkdir(parents=True, exist_ok=True)
    cache = ROOT / "cases" / "lcsc_snapshot_cache.json"
    summary: list[dict] = []

    print("=== [0] Case 1 Bad Spec (expect preflight REJECT 3 real errors) ===")
    bad = load_spec(ROOT / "cases/case1_usbc_ldo_power/bad_spec.json")
    bad_spec_issues = validate_spec(bad)
    bad_gate = run_stock_and_param_gate(bad, cache_path=cache, offline=False)
    bad_codes = sorted({i["code"] for i in bad_spec_issues + bad_gate["issues"]})
    bad_ok = ("LCSC_OUT_OF_STOCK" in bad_codes and "LCSC_VALUE_MISMATCH" in bad_codes and "USBC_CC_PULLDOWN_MISSING" in bad_codes)
    print(f"  Intercepted codes: {bad_codes} -> {'PASS' if bad_ok else 'FAIL'}")
    summary.append({"case": "case1_bad_intercept", "ok": bad_ok, "codes": bad_codes})

    print("\n=== [1] Case 1: USB-C 5V->3.3V LDO (100% Native Build + Cold-Start DRC + Audit) ===")
    c1_spec = load_spec(ROOT / "cases/case1_usbc_ldo_power/spec.json")
    c1_ok, c1_rep = _run_build_pipeline(c1_spec, out_root / "case1_usbc_ldo_power", cache_path=str(cache))
    print(f"  Result: {'PASS' if c1_ok else 'FAIL'} elapsed={c1_rep.get('elapsed_s')}s stage={c1_rep.get('stage')}")
    summary.append({"case": "case1_usbc_ldo_power", "ok": c1_ok, "report": c1_rep})

    print("\n=== [2A] Case 2 V1: LED + Divider Base Build ===")
    c2_v1 = load_spec(ROOT / "cases/case2_led_driver_patch/spec_v1.json")
    c2_dir = out_root / "case2_led_driver_patch"
    c2v1_ok, c2v1_rep = _run_build_pipeline(c2_v1, c2_dir, cache_path=str(cache))
    print(f"  Result: {'PASS' if c2v1_ok else 'FAIL'} elapsed={c2v1_rep.get('elapsed_s')}s stage={c2v1_rep.get('stage')}")
    summary.append({"case": "case2_v1_base", "ok": c2v1_ok, "report": c2v1_rep})

    print("\n=== [2B] Case 2 V2: Surgical Incremental Patch (reroute VSENSE only) ===")
    c2_v2 = load_spec(ROOT / "cases/case2_led_driver_patch/spec_v2_patch.json")
    snap = c2_dir / "route_snapshot.json"
    c2v2_ok, c2v2_rep = _run_build_pipeline(
        c2_v2,
        out_root / "case2_led_driver_patch_v2",
        cache_path=str(cache),
        snapshot_path=snap if snap.is_file() else None,
        reroute_nets={"VSENSE"},
    )
    print(f"  Result: {'PASS' if c2v2_ok else 'FAIL'} elapsed={c2v2_rep.get('elapsed_s')}s stage={c2v2_rep.get('stage')}")
    summary.append({"case": "case2_v2_patch", "ok": c2v2_ok, "report": c2v2_rep})

    print("\n=== [3] Case 3: Dual-Wing FPC Keepout Bridge (.DRL Zero Drills Audit) ===")
    c3_spec = load_spec(ROOT / "cases/case3_fpc_keepout_bridge/spec.json")
    c3_ok, c3_rep = _run_build_pipeline(c3_spec, out_root / "case3_fpc_keepout_bridge", cache_path=str(cache))
    print(f"  Result: {'PASS' if c3_ok else 'FAIL'} elapsed={c3_rep.get('elapsed_s')}s stage={c3_rep.get('stage')}")
    summary.append({"case": "case3_fpc_keepout_bridge", "ok": c3_ok, "report": c3_rep})

    out_summary = out_root / "SUMMARY.json"
    out_summary.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    all_ok = all(s["ok"] for s in summary)
    print(f"\n=== ALL DONE: {'ALL PASS' if all_ok else 'SOME FAILED'} ({out_summary}) ===")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
