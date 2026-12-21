"""Pre-design LCSC real-time stock, MOQ, and electrical parameter cross-check gate."""

from __future__ import annotations

import concurrent.futures
import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from .spec import collect_lcsc_requirements, value_matches

LCSC_DETAIL_URL = "https://wmsc.lcsc.com/ftps/wm/product/detail?productCode={cid}"


def fetch_lcsc_detail(cid: str, timeout_s: float = 12.0) -> dict[str, Any]:
    """Query public LCSC product detail endpoint for real-time stock and attributes."""
    req = urllib.request.Request(
        LCSC_DETAIL_URL.format(cid=cid),
        headers={"User-Agent": "lceda-native-flow/0.1", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    res = payload.get("result") or {}
    if not res:
        raise ValueError(f"LCSC 返回空 result: {cid}")

    param_texts: list[str] = []
    for k in ("productModel", "productNameEn", "productIntroEn", "encapStandard", "brandNameEn"):
        if res.get(k):
            param_texts.append(str(res[k]))
    for pv in res.get("paramVOList") or []:
        name = pv.get("paramNameEn") or pv.get("paramName") or ""
        val = pv.get("paramValueEn") or pv.get("paramValue") or ""
        if val:
            param_texts.append(f"{name}={val}" if name else str(val))

    prices = res.get("productPriceList") or []
    unit_price_usd: float | None = None
    if prices and isinstance(prices[0], dict) and prices[0].get("productPrice") is not None:
        try:
            unit_price_usd = float(prices[0]["productPrice"])
        except (TypeError, ValueError):
            unit_price_usd = None

    return {
        "lcsc": cid,
        "model": res.get("productModel") or "",
        "package": res.get("encapStandard") or "",
        "stock": int(res.get("stockNumber") or 0),
        "moq": int(res.get("minBuyNumber") or 1),
        "unit_price_usd": unit_price_usd,
        "brand": res.get("brandNameEn") or "",
        "smt_type": res.get("productType") or "",
        "texts": param_texts,
    }


def run_stock_and_param_gate(
    spec: dict[str, Any],
    cache_path: str | Path | None = None,
    offline: bool = False,
    save_cache_path: str | Path | None = None,
    max_workers: int = 8,
) -> dict[str, Any]:
    """Check stock, MOQ, expected_value, and expected_keywords for every unique LCSC C-code."""
    reqs = collect_lcsc_requirements(spec)
    cache: dict[str, dict[str, Any]] = {}
    if cache_path and Path(cache_path).is_file():
        cache = json.loads(Path(cache_path).read_text(encoding="utf-8"))

    details: dict[str, dict[str, Any]] = {}
    issues: list[dict[str, Any]] = []
    to_fetch: list[str] = []

    for r in reqs:
        cid = r["lcsc"]
        if offline:
            if cid in cache:
                details[cid] = cache[cid]
            else:
                issues.append(
                    {
                        "severity": "error",
                        "code": "LCSC_CACHE_MISS",
                        "lcsc": cid,
                        "refs": r["refs"],
                        "message": f"离线模式下缺少 {cid} 的缓存数据",
                    }
                )
        else:
            to_fetch.append(cid)

    if to_fetch:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(max_workers, len(to_fetch))) as ex:
            futs = {ex.submit(fetch_lcsc_detail, cid): cid for cid in to_fetch}
            for fut in concurrent.futures.as_completed(futs):
                cid = futs[fut]
                try:
                    details[cid] = fut.result()
                except (urllib.error.URLError, TimeoutError, ValueError, KeyError, json.JSONDecodeError) as e:
                    if cid in cache:
                        details[cid] = cache[cid]
                    else:
                        issues.append(
                            {
                                "severity": "error",
                                "code": "LCSC_FETCH_FAILED",
                                "lcsc": cid,
                                "message": f"拉取 {cid} 实时库存失败: {e}",
                            }
                        )

    if save_cache_path and details:
        p = Path(save_cache_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        merged = dict(cache)
        merged.update(details)
        p.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")

    parts_report: list[dict[str, Any]] = []
    for r in reqs:
        cid = r["lcsc"]
        info = details.get(cid)
        if not info:
            parts_report.append({"lcsc": cid, "refs": r["refs"], "ok": False, "reason": "missing_detail"})
            continue

        part_ok = True
        part_notes: list[str] = []
        stock = int(info.get("stock", 0))
        moq = int(info.get("moq", 1))
        required_min = max(r["qty"], r["min_stock"])

        if stock <= 0:
            part_ok = False
            msg = f"{cid} ({','.join(r['refs'])}) 实时库存为 0（缺货）"
            part_notes.append(msg)
            issues.append(
                {
                    "severity": "error",
                    "code": "LCSC_OUT_OF_STOCK",
                    "lcsc": cid,
                    "refs": r["refs"],
                    "stock": stock,
                    "message": msg,
                }
            )
        elif stock < required_min:
            part_ok = False
            msg = f"{cid} ({','.join(r['refs'])}) 库存偏低: stock={stock} < min_stock={required_min}"
            part_notes.append(msg)
            issues.append(
                {
                    "severity": "error",
                    "code": "LCSC_LOW_STOCK",
                    "lcsc": cid,
                    "refs": r["refs"],
                    "stock": stock,
                    "min_stock": required_min,
                    "message": msg,
                }
            )

        if moq > r["qty"]:
            moq_msg = f"{cid} ({','.join(r['refs'])}) 起订量 MOQ={moq} 大于单板用量 qty={r['qty']}（打样/小批量需注意起订差额）"
            part_notes.append(moq_msg)
            issues.append(
                {
                    "severity": "warning",
                    "code": "LCSC_MOQ_EXCEEDS_QTY",
                    "lcsc": cid,
                    "refs": r["refs"],
                    "moq": moq,
                    "qty": r["qty"],
                    "message": moq_msg,
                }
            )

        texts = list(info.get("texts") or [])
        if info.get("model"):
            texts.insert(0, str(info["model"]))

        for exp_val in r["expected_values"]:
            matched, note = value_matches(exp_val, texts)
            part_notes.append(note)
            if not matched:
                part_ok = False
                issues.append(
                    {
                        "severity": "error",
                        "code": "LCSC_VALUE_MISMATCH",
                        "lcsc": cid,
                        "refs": r["refs"],
                        "expected_value": exp_val,
                        "actual_model": info.get("model", ""),
                        "message": f"{cid} ({','.join(r['refs'])}) {note}",
                    }
                )

        joined_low = " | ".join(texts).lower()
        for kw in r["expected_keywords"]:
            if kw.lower() not in joined_low:
                part_ok = False
                msg = f"{cid} ({','.join(r['refs'])}) 缺少预期型号/参数关键词 '{kw}' (model={info.get('model','')})"
                part_notes.append(msg)
                issues.append(
                    {
                        "severity": "error",
                        "code": "LCSC_KEYWORD_MISMATCH",
                        "lcsc": cid,
                        "refs": r["refs"],
                        "keyword": kw,
                        "actual_model": info.get("model", ""),
                        "message": msg,
                    }
                )

        parts_report.append(
            {
                "lcsc": cid,
                "refs": r["refs"],
                "model": info.get("model", ""),
                "package": info.get("package", ""),
                "stock": stock,
                "moq": moq,
                "qty": r["qty"],
                "ok": part_ok,
                "notes": part_notes,
            }
        )

    passed = not any(i["severity"] == "error" for i in issues)
    return {"ok": passed, "offline": offline, "parts": parts_report, "issues": issues}
