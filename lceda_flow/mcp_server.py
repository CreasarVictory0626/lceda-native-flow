"""Pure-stdlib MCP stdio server (JSON-RPC 2.0) for lceda-native-flow.

Exposes six tools with zero third-party pip dependencies:
- lceda_doctor
- lceda_list_cases
- lceda_preflight
- lceda_audit
- lceda_build
- lceda_patch
"""

from __future__ import annotations

import contextlib
import json
import sys
from pathlib import Path
from typing import Any, Callable

from .audit import run_four_way_audit
from .cli import _run_build_pipeline
from .lcsc_gate import run_stock_and_param_gate
from .session import LcedaSession
from .spec import load_spec, validate_spec

SERVER_NAME = "lceda-native-flow"
SERVER_VERSION = "0.1.0"
DEFAULT_PROTOCOL_VERSION = "2024-11-05"
SUPPORTED_PROTOCOL_VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18")
REPO_ROOT = Path(__file__).resolve().parent.parent


def _resolve_path(raw: str | None, base: Path = REPO_ROOT) -> Path | None:
    if not raw:
        return None
    p = Path(raw).expanduser()
    if p.is_absolute():
        return p
    cwd_cand = (Path.cwd() / p).resolve()
    if cwd_cand.exists():
        return cwd_cand
    return (base / p).resolve()


def _resolve_default_cache(cache_path: str | None) -> str | None:
    if cache_path:
        p = _resolve_path(cache_path)
        return str(p) if p else cache_path
    default_cache = REPO_ROOT / "cases" / "lcsc_snapshot_cache.json"
    return str(default_cache) if default_cache.is_file() else None


def _tool_doctor(args: dict[str, Any]) -> dict[str, Any]:
    lceda_bin = args.get("lceda_bin")
    try:
        sess = LcedaSession(binary=lceda_bin)
        return {
            "ok": True,
            "version": sess.version_header(),
            "binary": sess.binary,
            "doctor": sess.doctor(),
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _tool_list_cases(args: dict[str, Any]) -> dict[str, Any]:
    cases_dir = _resolve_path(args.get("cases_dir")) or (REPO_ROOT / "cases")
    out_dir = _resolve_path(args.get("out_dir")) or (REPO_ROOT / "out" / "cases")

    specs: list[dict[str, Any]] = []
    if cases_dir.is_dir():
        for fp in sorted(cases_dir.rglob("*.json")):
            if fp.name == "lcsc_snapshot_cache.json":
                continue
            rel = str(fp.relative_to(cases_dir))
            entry: dict[str, Any] = {"file": rel, "path": str(fp)}
            try:
                data = json.loads(fp.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    entry["project_name"] = data.get("project_name")
                    entry["description"] = data.get("description", "")
                    entry["components"] = len(data.get("components") or [])
                    keepouts = (data.get("board") or {}).get("keepout_zones") or []
                    entry["keepout_zones"] = len(keepouts)
            except Exception as exc:
                entry["parse_error"] = str(exc)
            specs.append(entry)

    built_cases: list[dict[str, Any]] = []
    if out_dir.is_dir():
        for d in sorted(out_dir.iterdir()):
            if not d.is_dir():
                continue
            report_file = d / "ACCEPTANCE_REPORT.json"
            entry = {
                "case_dir": d.name,
                "path": str(d),
                "has_eprj3": any(d.glob("*.eprj3")),
                "has_epro2": any(d.glob("*.epro2")),
                "has_route_snapshot": (d / "route_snapshot.json").is_file(),
                "has_acceptance_report": report_file.is_file(),
            }
            if report_file.is_file():
                try:
                    rep = json.loads(report_file.read_text(encoding="utf-8"))
                    entry["ok"] = bool(rep.get("ok"))
                    entry["project_name"] = rep.get("project_name")
                except Exception:
                    pass
            built_cases.append(entry)

    summary_file = out_dir / "SUMMARY.json"
    cache_file = cases_dir / "lcsc_snapshot_cache.json"
    return {
        "ok": True,
        "cases_dir": str(cases_dir),
        "out_dir": str(out_dir),
        "has_lcsc_cache": cache_file.is_file(),
        "lcsc_cache_path": str(cache_file) if cache_file.is_file() else None,
        "summary_exists": summary_file.is_file(),
        "summary_path": str(summary_file) if summary_file.is_file() else None,
        "specs": specs,
        "built_cases": built_cases,
    }


def _tool_preflight(args: dict[str, Any]) -> dict[str, Any]:
    raw_spec = args.get("spec_path")
    if not raw_spec or not isinstance(raw_spec, str):
        raise ValueError("spec_path (string) is required")
    spec_path = _resolve_path(raw_spec)
    assert spec_path is not None
    spec = load_spec(spec_path)
    spec_issues = validate_spec(spec)
    spec_errs = [i for i in spec_issues if i.get("severity") == "error"]
    cache = _resolve_default_cache(args.get("cache_path"))
    gate = run_stock_and_param_gate(
        spec,
        cache_path=cache,
        offline=bool(args.get("offline", False)),
    )
    ok = (not spec_errs) and bool(gate.get("ok"))
    return {
        "ok": ok,
        "spec_path": str(spec_path),
        "project_name": spec.get("project_name"),
        "spec_issues": spec_issues,
        "lcsc_gate": gate,
    }


def _tool_audit(args: dict[str, Any]) -> dict[str, Any]:
    raw_spec = args.get("spec_path")
    raw_dir = args.get("project_dir")
    if not raw_spec or not isinstance(raw_spec, str):
        raise ValueError("spec_path (string) is required")
    if not raw_dir or not isinstance(raw_dir, str):
        raise ValueError("project_dir (string) is required")
    spec_path = _resolve_path(raw_spec)
    proj_dir = _resolve_path(raw_dir)
    assert spec_path is not None and proj_dir is not None
    spec = load_spec(spec_path)

    drc = None
    raw_drc = args.get("drc_json")
    if raw_drc:
        drc_path = _resolve_path(raw_drc)
        if drc_path is None or not drc_path.is_file():
            raise FileNotFoundError(f"DRC JSON not found: {raw_drc}")
        drc = json.loads(drc_path.read_text(encoding="utf-8"))

    cache = _resolve_default_cache(args.get("cache_path"))
    return run_four_way_audit(
        spec,
        proj_dir,
        drc_report=drc,
        cache_path=cache,
        offline=bool(args.get("offline", False)),
    )


def _tool_build(args: dict[str, Any]) -> dict[str, Any]:
    raw_spec = args.get("spec_path")
    raw_out = args.get("out_dir")
    if not raw_spec or not isinstance(raw_spec, str):
        raise ValueError("spec_path (string) is required")
    if not raw_out or not isinstance(raw_out, str):
        raise ValueError("out_dir (string) is required")
    spec_path = _resolve_path(raw_spec)
    assert spec_path is not None
    out_dir = Path(raw_out).expanduser()
    if not out_dir.is_absolute():
        out_dir = (Path.cwd() / out_dir).resolve()
    spec = load_spec(spec_path)
    cache = _resolve_default_cache(args.get("cache_path"))
    _ok, report = _run_build_pipeline(
        spec,
        out_dir,
        lceda_bin=args.get("lceda_bin"),
        cache_path=cache,
        offline=bool(args.get("offline", False)),
        skip_cold_start=bool(args.get("skip_cold_start", False)),
    )
    return report


def _tool_patch(args: dict[str, Any]) -> dict[str, Any]:
    raw_spec = args.get("spec_path")
    raw_snap = args.get("snapshot_path")
    raw_out = args.get("out_dir")
    raw_nets = args.get("reroute_nets")
    if not raw_spec or not isinstance(raw_spec, str):
        raise ValueError("spec_path (string) is required")
    if not raw_snap or not isinstance(raw_snap, str):
        raise ValueError("snapshot_path (string) is required")
    if not raw_out or not isinstance(raw_out, str):
        raise ValueError("out_dir (string) is required")
    if isinstance(raw_nets, str):
        nets = {n.strip() for n in raw_nets.split(",") if n.strip()}
    elif isinstance(raw_nets, list):
        nets = {str(n).strip() for n in raw_nets if str(n).strip()}
    else:
        raise ValueError("reroute_nets (list of strings or comma-separated string) is required")
    if not nets:
        raise ValueError("reroute_nets must contain at least one net name")

    spec_path = _resolve_path(raw_spec)
    snap_path = _resolve_path(raw_snap)
    assert spec_path is not None and snap_path is not None
    out_dir = Path(raw_out).expanduser()
    if not out_dir.is_absolute():
        out_dir = (Path.cwd() / out_dir).resolve()
    spec = load_spec(spec_path)
    cache = _resolve_default_cache(args.get("cache_path"))
    _ok, report = _run_build_pipeline(
        spec,
        out_dir,
        lceda_bin=args.get("lceda_bin"),
        cache_path=cache,
        offline=bool(args.get("offline", False)),
        snapshot_path=snap_path,
        reroute_nets=nets,
        skip_cold_start=bool(args.get("skip_cold_start", False)),
    )
    return report


TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "lceda_doctor",
        "description": "Check local JLCEDA Pro (lceda-pro) CLI binary, version, and live connection state.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "lceda_bin": {"type": "string", "description": "Optional explicit path to lceda-pro binary."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "lceda_list_cases",
        "description": "List available board_spec.json templates under cases/ and built native artifacts under out/cases/.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "cases_dir": {"type": "string", "description": "Optional override directory for spec JSON files."},
                "out_dir": {"type": "string", "description": "Optional override directory for built outputs."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "lceda_preflight",
        "description": "Run deterministic pre-design gates: board_spec schema, electrical rules (e.g. Type-C CC1/CC2 5.1k), LCSC stock, MOQ, and value/keyword cross-check.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "spec_path": {"type": "string", "description": "Path to board_spec.json."},
                "cache_path": {"type": "string", "description": "Optional LCSC snapshot cache JSON path."},
                "offline": {"type": "boolean", "description": "If true, validate strictly against cache_path without network requests.", "default": False},
            },
            "required": ["spec_path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "lceda_audit",
        "description": "Run four-in-one manufacturing audit: native Gerber completeness (zero KiCad zips), Excellon .DRL zero-drill keepout check, BOM TP* exclusion & LCSC stock, and optional cold-start DRC report.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "spec_path": {"type": "string", "description": "Path to board_spec.json."},
                "project_dir": {"type": "string", "description": "Output project directory containing manufacturing/."},
                "drc_json": {"type": "string", "description": "Optional JSON file containing cold-start DRC results."},
                "cache_path": {"type": "string", "description": "Optional LCSC snapshot cache JSON path."},
                "offline": {"type": "boolean", "description": "If true, check BOM LCSC stock offline via cache.", "default": False},
            },
            "required": ["spec_path", "project_dir"],
            "additionalProperties": False,
        },
    },
    {
        "name": "lceda_build",
        "description": "Run full 100% native JLCEDA Pro (.eprj3) build: preflight -> unauthenticated .eprj3 bootstrap -> native schematic -> PCB pad extraction -> PathFinder routing -> pours -> Gerber/BOM/CPL/.epro2 -> cold-start DRC -> audit.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "spec_path": {"type": "string", "description": "Path to board_spec.json."},
                "out_dir": {"type": "string", "description": "Directory for output .eprj3, manufacturing/, and reports."},
                "lceda_bin": {"type": "string", "description": "Optional explicit path to lceda-pro binary."},
                "cache_path": {"type": "string", "description": "Optional LCSC snapshot cache JSON path."},
                "offline": {"type": "boolean", "default": False},
                "skip_cold_start": {"type": "boolean", "default": False},
            },
            "required": ["spec_path", "out_dir"],
            "additionalProperties": False,
        },
    },
    {
        "name": "lceda_patch",
        "description": "Run surgical incremental PCB patch: freeze unaffected tracks & vias from snapshot_path and reroute only reroute_nets, then rebuild native .eprj3, verify cold-start DRC, and audit.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "spec_path": {"type": "string", "description": "Path to updated board_spec.json."},
                "snapshot_path": {"type": "string", "description": "Path to base route_snapshot.json."},
                "reroute_nets": {
                    "oneOf": [
                        {"type": "array", "items": {"type": "string"}},
                        {"type": "string"},
                    ],
                    "description": "Net names to reroute (array or comma-separated string).",
                },
                "out_dir": {"type": "string", "description": "Directory for patched .eprj3 and manufacturing exports."},
                "lceda_bin": {"type": "string", "description": "Optional explicit path to lceda-pro binary."},
                "cache_path": {"type": "string", "description": "Optional LCSC snapshot cache JSON path."},
                "offline": {"type": "boolean", "default": False},
                "skip_cold_start": {"type": "boolean", "default": False},
            },
            "required": ["spec_path", "snapshot_path", "reroute_nets", "out_dir"],
            "additionalProperties": False,
        },
    },
]

TOOL_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "lceda_doctor": _tool_doctor,
    "lceda_list_cases": _tool_list_cases,
    "lceda_preflight": _tool_preflight,
    "lceda_audit": _tool_audit,
    "lceda_build": _tool_build,
    "lceda_patch": _tool_patch,
}


def _rpc_result(req_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _rpc_error(req_id: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


def handle_request(message: dict[str, Any]) -> dict[str, Any] | None:
    """Process one decoded JSON-RPC 2.0 request/notification dict."""
    if not isinstance(message, dict):
        return _rpc_error(None, -32600, "Invalid Request: expected JSON object")

    has_id = "id" in message
    req_id = message.get("id")
    method = message.get("method")
    params = message.get("params") or {}

    if message.get("jsonrpc") != "2.0" or not isinstance(method, str):
        return _rpc_error(req_id if has_id else None, -32600, "Invalid Request")

    # Notifications have no id (e.g. notifications/initialized, notifications/cancelled)
    if not has_id or method.startswith("notifications/"):
        return None

    if method == "initialize":
        req_ver = params.get("protocolVersion") if isinstance(params, dict) else None
        proto = req_ver if req_ver in SUPPORTED_PROTOCOL_VERSIONS else DEFAULT_PROTOCOL_VERSION
        return _rpc_result(
            req_id,
            {
                "protocolVersion": proto,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            },
        )

    if method == "ping":
        return _rpc_result(req_id, {})

    if method == "tools/list":
        return _rpc_result(req_id, {"tools": TOOL_DEFINITIONS})

    if method == "tools/call":
        if not isinstance(params, dict):
            return _rpc_error(req_id, -32602, "Invalid params: expected object")
        name = params.get("name")
        arguments = params.get("arguments")
        if arguments is None:
            arguments = {}
        if not isinstance(name, str) or not isinstance(arguments, dict):
            return _rpc_error(req_id, -32602, "Invalid params: name must be string and arguments must be object")
        handler = TOOL_HANDLERS.get(name)
        if handler is None:
            return _rpc_error(req_id, -32602, f"Unknown tool: {name}")
        try:
            with contextlib.redirect_stdout(sys.stderr):
                payload = handler(arguments)
            return _rpc_result(
                req_id,
                {
                    "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}],
                    "isError": False,
                },
            )
        except Exception as exc:
            err_payload = {"ok": False, "tool": name, "error": str(exc), "type": type(exc).__name__}
            return _rpc_result(
                req_id,
                {
                    "content": [{"type": "text", "text": json.dumps(err_payload, ensure_ascii=False, indent=2)}],
                    "isError": True,
                },
            )

    return _rpc_error(req_id, -32601, f"Method not found: {method}")


def serve_stdio(in_stream: Any = None, out_stream: Any = None) -> int:
    """Run newline-delimited JSON-RPC 2.0 MCP server loop over stdio."""
    reader = in_stream if in_stream is not None else sys.stdin
    writer = out_stream if out_stream is not None else sys.stdout

    for raw_line in reader:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            resp = _rpc_error(None, -32700, f"Parse error: {exc.msg}")
            writer.write(json.dumps(resp, ensure_ascii=False) + "\n")
            writer.flush()
            continue

        resp = handle_request(msg)
        if resp is not None:
            writer.write(json.dumps(resp, ensure_ascii=False) + "\n")
            writer.flush()
    return 0


def main() -> int:
    return serve_stdio()


if __name__ == "__main__":
    raise SystemExit(main())
