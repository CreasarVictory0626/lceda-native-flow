"""Neutral IR (board_spec.json) loader, validator, and pre-EDA electrical rule checker."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

CID_RE = re.compile(r"^C\d+$")


def parse_ohms(text: str) -> float | None:
    """Parse common resistor value strings (e.g. '5.1k', '5.1kΩ', '10R', '100mR', '4.7MΩ') into ohms."""
    if not text:
        return None
    s = (
        str(text)
        .strip()
        .replace("Ω", "R")
        .replace("ohm", "R")
        .replace("OHM", "R")
        .replace("ω", "R")
        .replace("±", " ")
    )
    # Match e.g. 5.1k, 4.7kR, 10R, 22k, 100mR, 1M, 0R
    m = re.search(r"(?<![A-Za-z0-9.])(\d+(?:\.\d+)?)\s*(m|k|K|M|G)?\s*R?(?![A-Za-z0-9])", s)
    if not m:
        # Match R-notation like 4K7, 5K1, 2R2
        m2 = re.search(r"(?<![A-Za-z0-9])(\d+)\s*([mRkKMG])\s*(\d+)(?![A-Za-z0-9])", s)
        if not m2:
            return None
        val = float(f"{m2.group(1)}.{m2.group(3)}")
        unit = m2.group(2)
    else:
        val = float(m.group(1))
        unit = m.group(2) or ""
    scale = {"m": 1e-3, "": 1.0, "R": 1.0, "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9}.get(unit, 1.0)
    return val * scale


def parse_farads(text: str) -> float | None:
    """Parse common capacitor value strings (e.g. '100nF', '10uF', '2.2μF', '220pF') into farads."""
    if not text:
        return None
    s = str(text).strip().replace("μ", "u").replace("µ", "u")
    m = re.search(r"(?<![A-Za-z0-9.])(\d+(?:\.\d+)?)\s*([pnuUmM])F?(?![A-Za-z0-9])", s)
    if not m:
        return None
    val = float(m.group(1))
    scale = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "U": 1e-6, "m": 1e-3, "M": 1e-3}[m.group(2)]
    return val * scale


def value_matches(expected: str, actual_texts: list[str], rel_tol: float = 0.05) -> tuple[bool, str]:
    """Check whether expected passive value (R or C) matches any attribute/name string."""
    exp_low = expected.strip().lower().replace("μ", "u").replace("µ", "u").replace("ω", "ohm")
    combined = " | ".join(str(t) for t in actual_texts if t)
    comb_low = combined.lower().replace("μ", "u").replace("µ", "u").replace("ω", "ohm")

    # Capacitor check if contains F/pF/nF/uF
    if re.search(r"[pnum]f\b|\d+f\b", exp_low):
        exp_f = parse_farads(expected)
        if exp_f is not None:
            for t in actual_texts:
                act_f = parse_farads(str(t))
                if act_f is not None and abs(act_f - exp_f) <= exp_f * rel_tol:
                    return True, f"电容值匹配: 期望 {expected} ≈ 实测 {t}"
            return False, f"电容值不匹配: 期望 {expected}, 实际属性 [{combined}]"

    # Resistor check if contains R/k/M/ohm/Ω
    if re.search(r"r\b|ohm|Ω|k\b|m\b|kω|mω|kΩ|MΩ|\d+k\d*|\d+r\d*", exp_low):
        exp_r = parse_ohms(expected)
        if exp_r is not None:
            for t in actual_texts:
                act_r = parse_ohms(str(t))
                if act_r is not None and exp_r > 0 and abs(act_r - exp_r) <= exp_r * rel_tol:
                    return True, f"阻值匹配: 期望 {expected} ≈ 实测 {t}"
                if exp_r == 0 and act_r == 0:
                    return True, f"阻值匹配: 0Ω ≈ 实测 {t}"
            return False, f"阻值不匹配: 期望 {expected}, 实际属性 [{combined}]"

    # Fallback substring match
    if exp_low in comb_low:
        return True, f"关键词匹配: '{expected}'"
    return False, f"参数不匹配: 期望 '{expected}', 实际属性 [{combined}]"


def load_spec(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("board_spec.json 顶层必须为 JSON 对象")
    return data


def validate_spec(spec: dict[str, Any]) -> list[dict[str, Any]]:
    """Return list of structured validation/ERC issues (empty == pass)."""
    issues: list[dict[str, Any]] = []

    def err(code: str, msg: str, ref: str | None = None, severity: str = "error") -> None:
        item: dict[str, Any] = {"severity": severity, "code": code, "message": msg}
        if ref:
            item["ref"] = ref
        issues.append(item)

    proj = spec.get("project_name")
    if not proj or not isinstance(proj, str):
        err("MISSING_PROJECT_NAME", "缺少有效的 project_name 字段")
    elif not re.match(r"^[A-Za-z0-9_-]+$", proj):
        err("INVALID_PROJECT_NAME", f"project_name '{proj}' 仅建议包含字母/数字/下划线/中划线")

    board = spec.get("board") or {}
    bw = float(board.get("width_mm", 0))
    bh = float(board.get("height_mm", 0))
    if bw <= 0 or bh <= 0:
        err("INVALID_BOARD_SIZE", f"板框尺寸无效: width_mm={bw}, height_mm={bh}")
    layers = int(board.get("layers", 2))
    if layers not in (2, 4):
        err("UNSUPPORTED_LAYERS", f"当前支持 2 或 4 层板，收到 layers={layers}")
    elif layers == 4:
        err(
            "FOUR_LAYER_TEMPLATE_PREVIEW",
            "内置免登录模板默认为 2 层板（Inner1..Inner32 未启用）；如需原生 4 层叠层请提供已有的 4 层 .eprj3 模板。",
            severity="warning",
        )

    comps = spec.get("components")
    if not isinstance(comps, list) or not comps:
        err("EMPTY_COMPONENTS", "components 必须为非空数组")
        return issues

    refs_seen: set[str] = set()
    net_pins: dict[str, list[tuple[str, str]]] = {}
    comp_by_ref: dict[str, dict[str, Any]] = {}

    for c in comps:
        ref = str(c.get("ref", "")).strip()
        if not ref:
            err("MISSING_REF", "存在缺少 ref 的器件")
            continue
        if ref in refs_seen:
            err("DUPLICATE_REF", f"器件位号重复: {ref}", ref)
        refs_seen.add(ref)
        comp_by_ref[ref] = c

        cid = str(c.get("lcsc", "")).strip()
        if not CID_RE.match(cid):
            err("INVALID_LCSC_ID", f"{ref} 的立创编号 '{cid}' 格式无效（应为 C+数字）", ref)

        pcb = c.get("pcb") or {}
        px = pcb.get("x_mm")
        py = pcb.get("y_mm")
        if px is None or py is None:
            err("MISSING_PCB_POS", f"{ref} 缺少 pcb.x_mm / pcb.y_mm 坐标", ref)
        else:
            pxf, pyf = float(px), float(py)
            if not (0.0 < pxf < bw and 0.0 < pyf < bh):
                err("COMP_OUT_OF_BOARD", f"{ref} 位置 ({pxf}, {pyf}) 超出板框 {bw}x{bh} mm", ref)

            # Check component placement vs keepout zones
            for kz in board.get("keepout_zones", []):
                if not kz.get("no_components", False):
                    continue
                layer = int(pcb.get("layer", 1))
                if layer in kz.get("layers", [1, 2]):
                    x0, y0, x1, y1 = (
                        float(kz["x0_mm"]),
                        float(kz["y0_mm"]),
                        float(kz["x1_mm"]),
                        float(kz["y1_mm"]),
                    )
                    if x0 <= pxf <= x1 and y0 <= pyf <= y1:
                        err(
                            "COMP_IN_KEEPOUT",
                            f"{ref} 位于禁放元件区 '{kz.get('name', 'keepout')}' ({x0},{y0})-({x1},{y1})",
                            ref,
                        )

        pins = c.get("pins") or {}
        if not isinstance(pins, dict) or not pins:
            err("EMPTY_PINS", f"{ref} 缺少 pins 网络映射", ref)
        for pnum, net in pins.items():
            ns = str(net).strip()
            if not ns or ns.upper() == "NC":
                continue
            net_pins.setdefault(ns, []).append((ref, str(pnum)))

    # Warn on dangling single-pin nets
    for net, endpoints in sorted(net_pins.items()):
        if len(endpoints) == 1:
            ref, pnum = endpoints[0]
            err(
                "SINGLE_PIN_NET",
                f"网络 '{net}' 仅连接了单脚 {ref}.{pnum}，请核对是否漏接或应标为 NC",
                ref,
                severity="warning",
            )

    # Optional deterministic ERC rules
    erc = spec.get("erc_checks") or {}
    if erc.get("require_usbc_cc_pulldown"):
        cc_targets = erc.get("usbc_cc_nets", ["CC1", "CC2"])
        gnd_names = set(spec.get("ground_ports", ["GND"]))
        for cc_net in cc_targets:
            eps = net_pins.get(cc_net, [])
            if not eps:
                err("USBC_MISSING_CC", f"启用了 USB-C CC 下拉检查，但未找到网络 '{cc_net}'")
                continue
            ok = False
            for ref, _ in eps:
                c = comp_by_ref[ref]
                if not ref.upper().startswith("R"):
                    continue
                other_nets = {str(n).strip() for n in (c.get("pins") or {}).values() if str(n).strip() != cc_net}
                if other_nets & gnd_names:
                    exp_v = str(c.get("expected_value") or c.get("role") or "")
                    r_ohm = parse_ohms(exp_v)
                    if r_ohm is not None and 4800.0 <= r_ohm <= 5400.0:
                        ok = True
                        break
            if not ok:
                err(
                    "USBC_CC_PULLDOWN_MISSING",
                    f"USB-C 网络 '{cc_net}' 缺少接至 GND 的 5.1kΩ 下拉电阻（可能导致 PD 充电头不供电）",
                )

    return issues


def collect_lcsc_requirements(spec: dict[str, Any]) -> list[dict[str, Any]]:
    """Aggregate unique C-codes with required quantity and expected value/keywords."""
    grouped: dict[str, dict[str, Any]] = {}
    for c in spec.get("components", []):
        cid = str(c["lcsc"]).strip()
        g = grouped.setdefault(
            cid,
            {
                "lcsc": cid,
                "refs": [],
                "qty": 0,
                "min_stock": 0,
                "expected_values": set(),
                "expected_keywords": set(),
                "is_test_point": bool(c.get("is_test_point", False)),
            },
        )
        g["refs"].append(c["ref"])
        g["qty"] += 1
        g["min_stock"] = max(g["min_stock"], int(c.get("min_stock", 20)))
        if c.get("expected_value"):
            g["expected_values"].add(str(c["expected_value"]))
        for kw in c.get("expected_keywords") or []:
            g["expected_keywords"].add(str(kw))

    result = []
    for cid in sorted(grouped):
        g = grouped[cid]
        result.append(
            {
                "lcsc": cid,
                "refs": g["refs"],
                "qty": g["qty"],
                "min_stock": g["min_stock"],
                "expected_values": sorted(g["expected_values"]),
                "expected_keywords": sorted(g["expected_keywords"]),
                "is_test_point": g["is_test_point"],
            }
        )
    return result
