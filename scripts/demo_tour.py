#!/usr/bin/env python3
"""Cinematic zero-dependency terminal walkthrough for lceda-native-flow.

Runs REAL repository checks suitable for both CI verification (--fast) and
a crisp 3-minute OBS demo recording (default paced mode).

Usage:
    python3 scripts/demo_tour.py            # Paced mode for 3:00 OBS recording
    python3 scripts/demo_tour.py --fast     # Fast CI mode (no sleeps)
    python3 scripts/demo_tour.py --live     # Hit live wmsc.lcsc.com instead of snapshot cache
    python3 scripts/demo_tour.py --no-color # Plain ASCII-safe output
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
EXPECTED_MCP_TOOLS = (
    "lceda_doctor",
    "lceda_list_cases",
    "lceda_preflight",
    "lceda_audit",
    "lceda_build",
    "lceda_patch",
)


class Palette:
    """Minimal ANSI color helper that honors NO_COLOR and --no-color."""

    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    def _wrap(self, code: str, text: str) -> str:
        return f"\033[{code}m{text}\033[0m" if self.enabled else text

    def bold(self, text: str) -> str:
        return self._wrap("1", text)

    def dim(self, text: str) -> str:
        return self._wrap("2", text)

    def cyan(self, text: str) -> str:
        return self._wrap("36", text)

    def green(self, text: str) -> str:
        return self._wrap("32", text)

    def yellow(self, text: str) -> str:
        return self._wrap("33", text)

    def red(self, text: str) -> str:
        return self._wrap("31", text)

    def magenta(self, text: str) -> str:
        return self._wrap("35", text)

    def navy_hdr(self, text: str) -> str:
        return self._wrap("1;37;44", text)


def _pause(seconds: float, fast: bool) -> None:
    if not fast and seconds > 0:
        time.sleep(seconds)


def _banner(pal: Palette, fast: bool) -> None:
    width = 74
    line = "═" * width
    row1 = "  lceda-native-flow  ·  100% Native JLCEDA Pro (.eprj3) AI Closed Loop".ljust(width)
    row2 = "  Zero KiCad  ·  Zero pip deps  ·  Real 3-Gate ERC/LCSC  ·  MCP + CLI".ljust(width)
    print(pal.cyan(f"╔{line}╗"))
    print(pal.cyan("║") + pal.bold(row1) + pal.cyan("║"))
    print(pal.cyan("║") + pal.dim(row2) + pal.cyan("║"))
    print(pal.cyan(f"╚{line}╝"))
    print()
    _pause(1.0, fast)


def _step_header(pal: Palette, idx: int, total: int, title: str, timestamp: str, fast: bool) -> None:
    print()
    print(pal.cyan("─" * 76))
    print(f"{pal.navy_hdr(f' STEP {idx}/{total} ')}  {pal.bold(title)}  {pal.dim(f'[{timestamp}]')}")
    print(pal.cyan("─" * 76))
    _pause(0.5, fast)


def _run_cmd(args: list[str], timeout: float = 30.0) -> tuple[int, str, str, float]:
    t0 = time.perf_counter()
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    try:
        proc = subprocess.run(
            args,
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return proc.returncode, proc.stdout, proc.stderr, time.perf_counter() - t0
    except subprocess.TimeoutExpired:
        return 124, "", f"command timed out after {timeout:.0f}s", time.perf_counter() - t0


def _print_cmd(pal: Palette, display_cmd: str) -> None:
    print(f"{pal.magenta('$')} {pal.bold(display_cmd)}")


def _step_doctor(pal: Palette, fast: bool) -> dict[str, Any]:
    _step_header(pal, 1, 6, "Native JLCEDA Pro Client Probe (doctor)", "0:25 - 0:38", fast)
    cmd = [sys.executable, "-m", "lceda_flow.cli", "doctor"]
    _print_cmd(pal, "python3 -m lceda_flow.cli doctor")
    rc, out, err, dt = _run_cmd(cmd, timeout=15.0)
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        data = {"ok": False, "error": (err or out).strip()[:200]}
    if rc == 0 and data.get("ok"):
        ver = str(data.get("version") or "").splitlines()[0].strip()
        print(f"  {pal.green('[PASS]')} client detected in {dt:.2f}s — {pal.bold(ver or 'lceda-pro ready')}")
        ok = True
    else:
        detail = str(data.get("error") or err or "lceda-pro not found").strip().splitlines()[0]
        print(f"  {pal.yellow('[WARN]')} headless client unavailable in this env ({detail})")
        print(f"         {pal.dim('Zero-key offline verification (Steps 2-6) continues normally.')}")
        ok = True  # Graceful when running in CI without desktop JLCEDA Pro installed
    _pause(1.8, fast)
    return {"step": "doctor", "ok": ok, "rc": rc, "elapsed_s": round(dt, 3)}


def _step_unittest(pal: Palette, fast: bool) -> dict[str, Any]:
    _step_header(pal, 2, 6, "Pure-Stdlib Regression Suite (unittest)", "0:38 - 0:55", fast)
    cmd = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"]
    _print_cmd(pal, "python3 -m unittest discover -s tests -v")
    rc, out, err, dt = _run_cmd(cmd, timeout=60.0)
    combined = (out + "\n" + err).strip()
    lines = [ln for ln in combined.splitlines() if ln.strip()]
    for ln in lines:
        if ln.endswith("... ok"):
            print(f"  {pal.green('✓')} {ln}")
        elif "FAIL" in ln or "ERROR" in ln:
            print(f"  {pal.red('✗')} {ln}")
        elif ln.startswith("Ran ") or ln == "OK":
            print(f"  {pal.bold(ln)}")
    ok = rc == 0
    m = re.search(r"Ran (\d+) tests? in ([0-9.]+)s", combined)
    summary = f"{m.group(1)} tests in {m.group(2)}s" if m else f"rc={rc}"
    badge = pal.green("[PASS]") if ok else pal.red("[FAIL]")
    print(f"  {badge} {summary}")
    _pause(2.0, fast)
    return {"step": "unittest", "ok": ok, "rc": rc, "summary": summary, "elapsed_s": round(dt, 3)}


def _preflight_args(spec_rel: str, live: bool) -> tuple[list[str], str]:
    cmd = [sys.executable, "-m", "lceda_flow.cli", "preflight", spec_rel]
    disp = f"python3 -m lceda_flow.cli preflight {spec_rel}"
    if not live:
        cmd.extend(["--cache", "cases/lcsc_snapshot_cache.json", "--offline"])
        disp += " --cache cases/lcsc_snapshot_cache.json --offline"
    return cmd, disp


def _step_preflight_bad(pal: Palette, fast: bool, live: bool) -> dict[str, Any]:
    _step_header(pal, 3, 6, "3-Gate Pre-Design Interception (bad_spec.json)", "0:55 - 1:25", fast)
    cmd, disp = _preflight_args("cases/case1_usbc_ldo_power/bad_spec.json", live)
    _print_cmd(pal, disp)
    rc, out, err, dt = _run_cmd(cmd, timeout=30.0)
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        print(f"  {pal.red('[FAIL]')} invalid JSON output: {(err or out)[:200]}")
        return {"step": "preflight_bad", "ok": False, "rc": rc, "elapsed_s": round(dt, 3)}

    spec_issues = data.get("spec_issues") or []
    gate_issues = (data.get("lcsc_gate") or {}).get("issues") or []
    codes: set[str] = set()
    for iss in spec_issues + gate_issues:
        code = str(iss.get("code", "UNKNOWN"))
        sev = str(iss.get("severity", "error")).upper()
        codes.add(code)
        color = pal.red if sev == "ERROR" else pal.yellow
        print(f"  {color(f'[{sev}]')} {pal.bold(code)}: {iss.get('message', '')[:120]}")
        _pause(0.35, fast)

    expected = {"LCSC_OUT_OF_STOCK", "LCSC_VALUE_MISMATCH", "USBC_CC_PULLDOWN_MISSING"}
    ok = (rc == 2) and (not data.get("ok")) and expected.issubset(codes)
    if ok:
        print(f"  {pal.green('[PASS]')} exit={rc} — blocked all 3 real failure modes before opening EDA ({dt:.2f}s)")
    else:
        print(f"  {pal.red('[FAIL]')} exit={rc}, codes={sorted(codes)}")
    print(f"  {pal.dim('Note: unique physical holes = Case1:11 (9 PTH+2 NPTH), Case2:3, Case3:2 (0 in 13..19mm bridge).')}")
    _pause(2.5, fast)
    return {"step": "preflight_bad", "ok": ok, "rc": rc, "codes": sorted(codes), "elapsed_s": round(dt, 3)}


def _step_preflight_good(pal: Palette, fast: bool, live: bool) -> dict[str, Any]:
    _step_header(pal, 4, 6, "Verified Spec Passes All Gates (spec.json)", "1:25 - 1:45", fast)
    cmd, disp = _preflight_args("cases/case1_usbc_ldo_power/spec.json", live)
    _print_cmd(pal, disp)
    rc, out, err, dt = _run_cmd(cmd, timeout=30.0)
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        print(f"  {pal.red('[FAIL]')} invalid JSON output: {(err or out)[:200]}")
        return {"step": "preflight_good", "ok": False, "rc": rc, "elapsed_s": round(dt, 3)}

    parts = (data.get("lcsc_gate") or {}).get("parts") or []
    print(f"  {'REF':<8} {'LCSC':<10} {'MODEL':<22} {'PKG':<8} {'STOCK':>10}  STATUS")
    for p in parts:
        refs = ",".join(p.get("refs") or [])
        status = pal.green("OK") if p.get("ok") else pal.red("ERR")
        print(
            f"  {refs:<8} {p.get('lcsc',''):<10} {str(p.get('model',''))[:21]:<22} "
            f"{str(p.get('package',''))[:7]:<8} {int(p.get('stock') or 0):>10,}  {status}"
        )
        _pause(0.15, fast)

    ok = (rc == 0) and bool(data.get("ok"))
    badge = pal.green("[PASS]") if ok else pal.red("[FAIL]")
    print(f"  {badge} exit={rc} — {len(parts)} unique LCSC parts verified, 0 ERC issues ({dt:.2f}s)")
    _pause(2.0, fast)
    return {"step": "preflight_good", "ok": ok, "rc": rc, "parts": len(parts), "elapsed_s": round(dt, 3)}


def _step_audit_summary(pal: Palette, fast: bool, live: bool) -> dict[str, Any]:
    _step_header(pal, 5, 6, "Verified 5/5 Cold-Start Scoreboard & Live .DRL Audit", "1:45 - 2:25", fast)
    summary_path = REPO_ROOT / "out" / "cases" / "SUMMARY.json"
    _print_cmd(pal, "inspect out/cases/SUMMARY.json")
    if not summary_path.is_file():
        print(f"  {pal.red('[FAIL]')} missing {summary_path.relative_to(REPO_ROOT)}")
        return {"step": "audit", "ok": False}

    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    print(
        f"  {'CASE':<25} {'SCH':>4} {'PCB':>4} {'RAT':>4} {'DRL':>4} {'BOM':>6} {'PATCH FREEZE':>14}  STATUS"
    )
    all_ok = True
    for item in summary:
        name = item.get("case", "?")
        ok_item = bool(item.get("ok"))
        all_ok = all_ok and ok_item
        rep = item.get("report")
        if not rep:
            n_codes = len(item.get("codes") or [])
            print(
                f"  {name:<25} {'—':>4} {'—':>4} {'—':>4} {'—':>4} {'—':>6} {f'{n_codes} codes':>14}  "
                f"{pal.green('PASS') if ok_item else pal.red('FAIL')}"
            )
            continue
        sch = rep["schematic"]["sch_drc_count"]
        pcb = rep["cold_start"]["pcb_errors"]
        rat = rep["cold_start"]["ratline_count"]
        drl = rep["audit"]["gerber"]["total_drills"]
        bom = f"{rep['audit']['bom']['rows']}/{rep['audit']['bom']['lcsc_count']}"
        rinfo = rep["pcb"]["route"]
        ratio = float(rinfo.get("frozen_segment_ratio") or 0.0)
        freeze_str = (
            f"{rinfo['kept_frozen_segments']}/36 ({ratio * 100:.1f}%)"
            if rinfo.get("kept_frozen_segments")
            else "—"
        )
        print(
            f"  {name:<25} {sch:>4} {pcb:>4} {rat:>4} {drl:>4} {bom:>6} {freeze_str:>14}  "
            f"{pal.green('PASS') if ok_item else pal.red('FAIL')}"
        )
        _pause(0.25, fast)

    print()
    cmd = [
        sys.executable,
        "-m",
        "lceda_flow.cli",
        "audit",
        "cases/case3_fpc_keepout_bridge/spec.json",
        "--project-dir",
        "out/cases/case3_fpc_keepout_bridge",
    ]
    disp = (
        "python3 -m lceda_flow.cli audit cases/case3_fpc_keepout_bridge/spec.json "
        "--project-dir out/cases/case3_fpc_keepout_bridge"
    )
    if not live:
        cmd.extend(["--cache", "cases/lcsc_snapshot_cache.json", "--offline"])
        disp += " --cache cases/lcsc_snapshot_cache.json --offline"
    _print_cmd(pal, disp)
    rc, out, err, dt = _run_cmd(cmd, timeout=30.0)
    live_ok = False
    try:
        aud = json.loads(out)
        hits = aud["gerber"]["keepout_hits"]
        foreign = aud["foreign_gerber_zips"]
        live_ok = (rc == 0) and bool(aud["ok"]) and (hits == []) and (foreign == [])
        print(
            f"  {pal.green('[PASS]') if live_ok else pal.red('[FAIL]')} "
            f"Case 3 live .DRL audit: drills={aud['gerber']['total_drills']}, "
            f"keepout_hits={hits}, foreign_gerber_zips={foreign} ({dt:.2f}s)"
        )
    except (json.JSONDecodeError, KeyError):
        print(f"  {pal.red('[FAIL]')} audit output error: {(err or out)[:200]}")

    print(f"  {pal.dim('Note: unique physical holes = Case1:11 (9 PTH+2 NPTH), Case2:3, Case3:2 (0 in 13..19mm bridge).')}")
    _pause(2.5, fast)
    return {"step": "audit", "ok": all_ok and live_ok, "cases": len(summary)}


def _step_mcp_check(pal: Palette, fast: bool) -> dict[str, Any]:
    _step_header(pal, 6, 6, "MCP Stdio Server Handshake (tools/list)", "2:25 - 2:50", fast)
    mcp_file = REPO_ROOT / "lceda_flow" / "mcp_server.py"
    if not mcp_file.is_file():
        print(f"  {pal.yellow('[SKIP]')} lceda_flow/mcp_server.py not present yet — skipping live RPC check.")
        print(f"         {pal.dim('See docs/MCP_SETUP.md for client configs (Claude Code, Cursor, Codex, Antigravity, OpenCode).')}")
        _pause(1.2, fast)
        return {"step": "mcp_tools_list", "ok": True, "skipped": True}

    _print_cmd(pal, "python3 -m lceda_flow.mcp_server  # JSON-RPC: initialize -> tools/list")
    requests = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "demo-tour", "version": "0.1.0"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
    ]
    payload = "\n".join(json.dumps(r) for r in requests) + "\n"
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "lceda_flow.mcp_server"],
            cwd=REPO_ROOT,
            input=payload,
            capture_output=True,
            text=True,
            timeout=15.0,
        )
    except subprocess.TimeoutExpired:
        print(f"  {pal.red('[FAIL]')} MCP server timed out")
        return {"step": "mcp_tools_list", "ok": False}

    dt = time.perf_counter() - t0
    responses: list[dict[str, Any]] = []
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            responses.append(json.loads(line))
        except json.JSONDecodeError:
            continue

    tools_resp = next((r for r in responses if r.get("id") == 2), None)
    if not tools_resp or "result" not in tools_resp:
        print(f"  {pal.red('[FAIL]')} missing tools/list response (stderr: {proc.stderr.strip()[:160]})")
        return {"step": "mcp_tools_list", "ok": False}

    tools = tools_resp["result"].get("tools") or []
    names = [str(t.get("name", "")) for t in tools]
    for t in tools:
        desc = str(t.get("description", "")).splitlines()[0][:64]
        print(f"  {pal.green('•')} {pal.bold(str(t.get('name', ''))):<20} {pal.dim(desc)}")
        _pause(0.18, fast)

    missing = [n for n in EXPECTED_MCP_TOOLS if n not in names]
    ok = (proc.returncode == 0) and (not missing)
    if ok:
        print(f"  {pal.green('[PASS]')} {len(names)} MCP tools registered over zero-dep stdio JSON-RPC ({dt:.2f}s)")
    else:
        print(f"  {pal.red('[FAIL]')} rc={proc.returncode}, missing={missing}")
    _pause(1.8, fast)
    return {"step": "mcp_tools_list", "ok": ok, "tools": names, "elapsed_s": round(dt, 3)}


def _closing_card(pal: Palette, results: list[dict[str, Any]], fast: bool) -> bool:
    all_ok = all(r.get("ok") for r in results)
    skipped = sum(1 for r in results if r.get("skipped"))
    print()
    print(pal.cyan("═" * 76))
    status = pal.green("ALL CHECKS PASSED") if all_ok else pal.red("CHECKS FAILED")
    note = f" ({skipped} skipped)" if skipped else ""
    print(f"  {pal.bold('DEMO TOUR SUMMARY:')} {status}{note}")
    print(f"  {pal.dim('Interactive showcase: open docs/showcase.html  |  Pitch deck: docs/PITCH_DECK.md')}")
    print(f"  {pal.dim('Tag: #嘉立创EDA AI生态热身赛  |  MIT License  |  Zero KiCad  |  Zero pip deps')}")
    print(pal.cyan("═" * 76))
    _pause(1.5, fast)
    return all_ok


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="ANSI terminal walkthrough for lceda-native-flow (CI & OBS recording ready)."
    )
    parser.add_argument("--fast", action="store_true", help="Disable pauses for fast CI runs.")
    parser.add_argument("--live", action="store_true", help="Query live wmsc.lcsc.com instead of offline snapshot cache.")
    parser.add_argument("--no-color", action="store_true", help="Disable ANSI color codes.")
    args = parser.parse_args(argv)

    color_on = (not args.no_color) and (not os.environ.get("NO_COLOR"))
    pal = Palette(enabled=color_on)

    _banner(pal, args.fast)
    results = [
        _step_doctor(pal, args.fast),
        _step_unittest(pal, args.fast),
        _step_preflight_bad(pal, args.fast, args.live),
        _step_preflight_good(pal, args.fast, args.live),
        _step_audit_summary(pal, args.fast, args.live),
        _step_mcp_check(pal, args.fast),
    ]
    return 0 if _closing_card(pal, results, args.fast) else 1


if __name__ == "__main__":
    sys.exit(main())
