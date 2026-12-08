"""HTML 报告与 JSON 摘要测试."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dilipa.report import render_html, summarize


def _report(path: str = "fw/bin/busybox", func: str = "strcpy") -> dict:
    return {
        "path": path,
        "e_type": "pe",
        "arch": "x86-64",
        "bits": 64,
        "entry": "0x140001000",
        "instruction_count": 1234,
        "calls": [
            {"address": "0x100c", "target_func": func, "section": ".text",
             "cwe": "CWE-120", "is_dangerous": True, "safe_alt": "strncpy",
             "risk_level": "high", "stack_capacity": 64},
            {"address": "0x1020", "target_func": "puts", "section": ".text",
             "cwe": None, "is_dangerous": False, "safe_alt": None,
             "risk_level": "none", "stack_capacity": None},
        ],
        "dangerous": [
            {"address": "0x100c", "target_func": func, "section": ".text",
             "cwe": "CWE-120", "is_dangerous": True, "safe_alt": "strncpy",
             "risk_level": "high", "stack_capacity": 64},
        ],
    }


def test_summarize_fields():
    s = summarize(_report())
    assert s["verdict"] == "has-danger"
    assert s["dangerous_count"] == 1
    assert s["call_count"] == 2
    assert s["cwe_distribution"] == {"CWE-120": 1}
    assert s["top_functions"] == [{"func": "strcpy", "count": 1}]


def test_summarize_clean():
    rep = _report()
    rep["dangerous"] = []
    s = summarize(rep)
    assert s["verdict"] == "clean"
    assert s["dangerous_count"] == 0
    assert s["cwe_distribution"] == {}


def test_render_html_single():
    doc = render_html([_report()], "9.9.9")
    assert doc.startswith("<!DOCTYPE html>")
    assert "CWE-120" in doc
    assert "strcpy" in doc
    assert "发现 1 处危险调用" in doc
    assert 'class="card"' in doc
    assert "全部调用（2 条）" in doc
    assert "Dilipa v9.9.9" in doc
    # 自包含: 不应引用任何外部资源
    assert "http://" not in doc and "https://" not in doc


def test_render_html_multi():
    doc = render_html([_report("fw/a"), _report("fw/b")], "1.0")
    assert "固件目录扫描报告（2 个文件）" in doc
    assert "fw/a" in doc and "fw/b" in doc
    assert "发现 2 处危险调用" in doc


def test_render_html_escapes_injection():
    doc = render_html([_report(func="<script>alert(1)</script>")], "1.0")
    assert "<script>alert(1)</script>" not in doc
    assert "&lt;script&gt;" in doc


def test_render_html_empty_report():
    doc = render_html([], "1.0")
    assert "<!DOCTYPE html>" in doc
    assert "未发现危险调用" in doc


def test_render_html_uses_demangled_name():
    """PE 的 C++ 修饰名应展示 demangle 后的可读签名."""
    rep = _report(func="??0QString@@QEAA@PEBD@Z")
    rep["dangerous"][0]["target_func_display"] = "QString::QString(char const *)"
    doc = render_html([rep], "1.0")
    assert "QString::QString(char const *)" in doc
