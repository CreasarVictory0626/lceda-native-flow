"""OpenAI-compatible LLM Agent closed loop for natural-language -> board_spec.json -> gate/DRC self-repair."""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from .lcsc_gate import run_stock_and_param_gate
from .spec import validate_spec

SYSTEM_PROMPT = """你是 lceda-native-flow 硬件设计智能体，目标是将自然语言电路需求编译为 100% 嘉立创原生闭环的 `board_spec.json`（零 KiCad 依赖）。

必须严格遵守以下 JSON 输出规范（仅输出一个 JSON 对象，不要附加额外解释）：
- project_name: 仅含字母/数字/下划线/中划线
- board: { width_mm, height_mm, corner_radius_mm, layers(2或4), copper_pours:[{net,layer,margin_mm,name}], keepout_zones:[{name,x0_mm,y0_mm,x1_mm,y1_mm,layers,no_components,no_vias,no_pours,no_wires}], silkscreen:[{text,x_mm,y_mm,layer,size_mil}] }
- design_rules: { default_track_width_mm, default_clearance_mm, via_diameter_mm, via_drill_mm, min_board_edge_mm, netclasses:{} }
- components: [{ ref, lcsc("Cxxxxx"), role, expected_value(阻容必填如"5.1k"/"100nF"/"10uF"), expected_keywords:[], min_stock, bom(bool), is_test_point(bool), sch:{x,y,rot}, pcb:{x_mm,y_mm,layer(1顶/2底),rot}, pins:{"1":"NET","2":"NC"} }]
- power_ports: [...]
- ground_ports: ["GND"]
- erc_checks: { require_usbc_cc_pulldown: bool }
- routing: { grid_mm, max_iterations, skip_pour_nets:[] }
- audit: { max_bom_excluded_prefixes:["TP"], expect_zero_drills_in_keepouts: true }

如果你收到门禁失败反馈（如缺货、阻容值错配、漏接 USB-C CC1/CC2 的 5.1kΩ 下拉电阻、器件落入禁放区、DRC 报错），请针对性修正并重新输出完整合法的 `board_spec.json`。"""


def _extract_json_obj(text: str) -> dict[str, Any]:
    s = text.strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s)
        s = re.sub(r"\s*```$", "", s)
    try:
        obj = json.loads(s)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass
    start = s.find("{")
    end = s.rfind("}")
    if start >= 0 and end > start:
        obj = json.loads(s[start : end + 1])
        if isinstance(obj, dict):
            return obj
    raise ValueError(f"模型输出未能解析为 JSON 对象: {s[:300]}")


def call_openai_compatible_chat(
    messages: list[dict[str, str]],
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    timeout_s: float = 90.0,
) -> str:
    """Zero-dependency OpenAI-compatible /chat/completions call (DeepSeek/Qwen/Gemini/Ollama)."""
    base = (base_url or os.environ.get("LCEDA_FLOW_API_BASE") or os.environ.get("OPENAI_BASE_URL") or "https://api.deepseek.com/v1").rstrip("/")
    key = api_key or os.environ.get("LCEDA_FLOW_API_KEY") or os.environ.get("OPENAI_API_KEY") or os.environ.get("DEEPSEEK_API_KEY") or ""
    mdl = model or os.environ.get("LCEDA_FLOW_MODEL") or "deepseek-chat"

    url = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"

    body = {
        "model": mdl,
        "temperature": 0.1,
        "messages": messages,
    }
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"LLM API 请求失败 HTTP {e.code}: {detail[:400]}") from e
    choices = payload.get("choices") or []
    if not choices:
        raise RuntimeError(f"LLM API 返回空 choices: {payload}")
    return str(choices[0]["message"]["content"])


def run_agent_loop(
    prompt: str,
    out_spec_path: str | Path,
    seed_spec: dict[str, Any] | None = None,
    max_rounds: int = 3,
    offline: bool = False,
    cache_path: str | Path | None = None,
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Iteratively ask LLM to synthesize or repair board_spec.json until spec + LCSC gates pass."""
    messages: list[dict[str, str]] = [{"role": "system", "content": SYSTEM_PROMPT}]
    user_msg = prompt
    if seed_spec is not None:
        user_msg += "\n\n当前待修复/参考的 board_spec.json 如下：\n" + json.dumps(seed_spec, ensure_ascii=False, indent=2)
    messages.append({"role": "user", "content": user_msg})

    history: list[dict[str, Any]] = []
    final_spec: dict[str, Any] | None = None
    out_p = Path(out_spec_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)

    for rnd in range(1, max_rounds + 1):
        reply = call_openai_compatible_chat(messages, model=model, base_url=base_url, api_key=api_key)
        messages.append({"role": "assistant", "content": reply})

        try:
            cand = _extract_json_obj(reply)
        except Exception as e:
            history.append({"round": rnd, "ok": False, "stage": "json_parse", "error": str(e)})
            messages.append({"role": "user", "content": f"JSON 解析失败：{e}。请严格只返回一个合法的 JSON 对象。"})
            continue

        spec_issues = validate_spec(cand)
        spec_errs = [i for i in spec_issues if i["severity"] == "error"]
        gate = run_stock_and_param_gate(cand, cache_path=cache_path, offline=offline) if not spec_errs else {"ok": False, "issues": []}
        all_errs = spec_errs + [i for i in gate.get("issues", []) if i.get("severity") == "error"]

        round_ok = len(all_errs) == 0
        history.append(
            {
                "round": rnd,
                "ok": round_ok,
                "spec_errors": len(spec_errs),
                "gate_errors": len(gate.get("issues", [])),
                "issues": all_errs,
            }
        )
        final_spec = cand
        out_p.write_text(json.dumps(cand, ensure_ascii=False, indent=2), encoding="utf-8")

        if round_ok:
            return {"ok": True, "rounds": rnd, "spec_path": str(out_p), "history": history}

        feedback = "确定性门禁未通过，请针对性修复下列问题并输出完整修正后的 board_spec.json：\n" + json.dumps(
            all_errs, ensure_ascii=False, indent=2
        )
        messages.append({"role": "user", "content": feedback})

    return {
        "ok": False,
        "rounds": max_rounds,
        "spec_path": str(out_p) if final_spec else None,
        "history": history,
    }
