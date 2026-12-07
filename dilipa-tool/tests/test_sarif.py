"""SARIF 输出 + scan-dir magic 识别测试 —— 纯转换, 不依赖真实样本."""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dilipa.sarif import to_sarif, SARIF_VERSION
from dilipa.cli import _is_elf_file


def _fake_report() -> dict:
    return {
        "path": "fw/bin/busybox",
        "dangerous": [
            {"address": "0x100c", "target_func": "strcpy", "cwe": "CWE-120",
             "category": "无界拷贝 (CWE-120/121)", "risk_level": "high",
             "safe_alt": "strncpy + 手动补 '\\0'", "stack_capacity": 64,
             "prove_supported": True, "file_offset": 76},
            {"address": "0x105a", "target_func": "snprintf", "cwe": "CWE-134",
             "category": "格式化字符串 (CWE-134)", "risk_level": "none",
             "safe_alt": "检查 format 是否可控", "stack_capacity": None,
             "prove_supported": False, "file_offset": 154},
        ],
    }


def test_sarif_structure():
    doc = to_sarif([_fake_report()], "0.0.0-test")
    assert doc["version"] == SARIF_VERSION
    assert "$schema" in doc
    run = doc["runs"][0]
    assert run["tool"]["driver"]["name"] == "dilipa"
    assert run["tool"]["driver"]["version"] == "0.0.0-test"
    rules = run["tool"]["driver"]["rules"]
    assert rules and all("id" in r and "properties" in r for r in rules)

    results = run["results"]
    assert len(results) == 2
    r0 = results[0]
    assert r0["ruleId"] == "DILIPA-strcpy"
    assert r0["level"] == "error"            # high → error
    assert r0["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] == "fw/bin/busybox"
    assert r0["locations"][0]["physicalLocation"]["region"]["byteOffset"] == 76
    assert r0["properties"]["cwe"] == "CWE-120"
    assert results[1]["level"] == "note"     # risk none → note


def test_sarif_multi_report_merge():
    a = _fake_report()
    b = {"path": "fw/usr/sbin/httpd", "dangerous": [_fake_report()["dangerous"][0]]}
    doc = to_sarif([a, b], "0.0.0")
    results = doc["runs"][0]["results"]
    assert len(results) == 3
    uris = {r["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] for r in results}
    assert uris == {"fw/bin/busybox", "fw/usr/sbin/httpd"}
    # rules 表不随文件数膨胀
    assert len(doc["runs"][0]["tool"]["driver"]["rules"]) == \
        len(to_sarif([], "x")["runs"][0]["tool"]["driver"]["rules"])


def test_sarif_uri_forward_slash():
    rep = _fake_report()
    rep["path"] = "samples\\danger-fixture.elf"
    doc = to_sarif([rep], "0.0.0")
    uri = doc["runs"][0]["results"][0]["locations"][0]["physicalLocation"]["artifactLocation"]["uri"]
    assert uri == "samples/danger-fixture.elf"
    assert "\\" not in uri


def test_is_elf_file_magic():
    with tempfile.TemporaryDirectory() as td:
        elf = Path(td) / "a.bin"
        elf.write_bytes(b"\x7fELF" + b"\x00" * 60)
        assert _is_elf_file(elf) is True

        txt = Path(td) / "b.txt"
        txt.write_bytes(b"#!/bin/sh\necho hi\n")
        assert _is_elf_file(txt) is False

        empty = Path(td) / "c"
        empty.write_bytes(b"")
        assert _is_elf_file(empty) is False
