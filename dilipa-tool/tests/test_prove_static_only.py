"""A4 —— 非 x86-64 架构 prove 必须明确标「仅静态」, 不能伪造动态验证结论."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dilipa.cli import _build_static_only_report
from dilipa.elf_parser import ElfInfo


class _FakeCall:
    address = 0x1234
    stack_capacity = 64
    target_func = "strcpy"
    cwe = "CWE-120"


def _arm_info() -> ElfInfo:
    return ElfInfo(
        path="fw/arm64/busybox",
        arch="ARM64", bits=64, endian="little",
        e_type="shared_object_or_PIE", entry=0x400000,
    )


def test_static_only_report_fields():
    rep = _build_static_only_report(_arm_info(), "strcpy", _FakeCall())
    assert rep["static_only"] is True
    assert rep["dynamic_supported"] is False
    assert rep["verdict"] == "inconclusive"
    assert rep["reason"] == "unsupported-arch:ARM64"
    assert rep["call_site"] == hex(0x1234)
    assert rep["capacity"] == 64
    assert "analyze" in rep["note"] and "scan-dir" in rep["note"]


def test_static_only_report_without_callsite():
    rep = _build_static_only_report(_arm_info(), "strcpy", None)
    assert rep["call_site"] is None
    assert rep["capacity"] is None
    assert rep["static_only"] is True


def test_prove_cli_degrades_on_arm():
    """把 x86-64 样本的 e_machine 改成 EM_AARCH64, 走真实 CLI 降级路径."""
    src = ROOT / "samples" / "test-minimal.elf"
    if not src.exists():
        subprocess.run([sys.executable, str(ROOT / "scripts" / "make_test_elf.py"), str(src)],
                       cwd=str(ROOT), check=True, capture_output=True, text=True)

    data = bytearray(src.read_bytes())
    data[0x12:0x14] = (0xB7).to_bytes(2, "little")   # EM_AARCH64

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        fx = Path(td) / "arm64-fake.elf"
        out = Path(td) / "arm64-fake.json"
        fx.write_bytes(bytes(data))

        proc = subprocess.run(
            [sys.executable, "-m", "dilipa", "prove", str(fx), "--func", "strcpy",
             "-o", str(out)],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        assert proc.returncode == 2, (proc.returncode, proc.stdout, proc.stderr)
        assert "仅支持 x86-64" in proc.stdout or "仅静态" in proc.stdout, proc.stdout

        rep = json.loads(out.read_text(encoding="utf-8"))
        assert rep["static_only"] is True
        assert rep["dynamic_supported"] is False
        assert rep["verdict"] == "inconclusive"
        assert rep["reason"] == "unsupported-arch:ARM64"
