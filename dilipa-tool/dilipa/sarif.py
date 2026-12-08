"""SARIF 2.1.0 输出 —— 把扫描报告转成 GitHub Code Scanning / VSCode 能读的格式.

SARIF 是静态分析结果的行业标准交换格式:
  https://docs.oasis-open.org/sarif/sarif/v2.1.0/sarif-v2.1.0.html

本模块只做「报告 → SARIF」的纯转换, 不做扫描. 支持单文件与多文件 (scan-dir)
合并成同一个 run —— 每个 target 是一条 result, artifactLocation.uri 区分文件.

二进制没有源码行号, 用 region.byteOffset (SARIF 2.1.0 允许) 指向文件内偏移.
"""
from __future__ import annotations

from .danger_funcs import DANGER_FUNCS, safe_replace

SARIF_VERSION = "2.1.0"
SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"

# risk_level → SARIF level
_LEVEL_MAP = {"high": "error", "medium": "warning", "low": "note", "none": "note"}


def _rules() -> list[dict]:
    """按危险函数生成 SARIF rules —— 每个函数一条, 便于报告里分类展示."""
    rules: list[dict] = []
    for name, _safe, cwe, prove_supported in DANGER_FUNCS:
        rules.append({
            "id": f"DILIPA-{name}",
            "name": name,
            "shortDescription": {"text": f"{name} ({cwe})"},
            "fullDescription": {
                "text": f"危险函数 {name}, 归类 {cwe}; "
                        f"动态验证{'支持' if prove_supported else '不支持'}."
            },
            "defaultConfiguration": {"level": "warning"},
            "help": {
                "text": f"建议改用: {safe_replace(name) or '详见 CWE 说明'}",
            },
            "properties": {
                "cwe": cwe,
                "proveSupported": prove_supported,
                "tags": ["security", cwe],
            },
        })
    return rules


def _uri(path: str) -> str:
    """SARIF 的 uri 用正斜杠 (Windows 反斜杠会让消费方解析失败)."""
    return str(path).replace("\\", "/")


def _result(target: str, call: dict) -> dict:
    func = call.get("target_func") or "unknown"
    func_disp = call.get("target_func_display") or func
    cwe = call.get("cwe") or ""
    alt = call.get("safe_alt") or ""
    level = _LEVEL_MAP.get(call.get("risk_level") or "none", "note")

    msg = f"危险调用 {func_disp}"
    if cwe:
        msg += f" ({cwe})"
    if alt:
        msg += f", 建议改用 {alt}"

    region: dict = {}
    if call.get("file_offset") is not None:
        region["byteOffset"] = int(call["file_offset"])

    return {
        "ruleId": f"DILIPA-{func}",      # 必须与 rules 表里的 id 一致 (用原始名)
        "level": level,
        "message": {"text": msg},
        "locations": [{
            "physicalLocation": {
                "artifactLocation": {"uri": _uri(target)},
                **({"region": region} if region else {}),
            }
        }],
        "properties": {
            "address": call.get("address"),
            "section": call.get("section"),
            "func": func,
            "cwe": cwe,
            "category": call.get("category"),
            "stackCapacity": call.get("stack_capacity"),
            "proveSupported": call.get("prove_supported"),
        },
    }


def to_sarif(reports: list[dict], tool_version: str) -> dict:
    """把一份或多份扫描报告转成 SARIF.

    每个 report 需含: path, dangerous(list[dict]), tools.original...
    只消费 `path` 与 `dangerous` 两个字段; 其他字段忽略.
    """
    results: list[dict] = []
    for rep in reports:
        target = rep.get("path") or "<unknown>"
        for call in rep.get("dangerous") or []:
            results.append(_result(target, call))

    return {
        "$schema": SARIF_SCHEMA,
        "version": SARIF_VERSION,
        "runs": [{
            "tool": {
                "driver": {
                    "name": "dilipa",
                    "version": tool_version,
                    "informationUri": "https://github.com/yghign/BinInsight",
                    "rules": _rules(),
                }
            },
            "results": results,
        }],
    }
