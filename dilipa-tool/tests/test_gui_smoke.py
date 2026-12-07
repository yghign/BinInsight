"""GUI 冒烟测试 —— 不创建窗口, 只验证 GUI 依赖的契约.

GUI 本身需要桌面环境, 无法在 CI 里点按钮; 但它依赖的三件事可以测:
  1. 格式识别 _detect_kind
  2. 扫描函数在 with_instructions=True 时给出带 section 的指令流
  3. 模块可导入 (语法 + 顶层导入链路正确)
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import dilipa.gui  # noqa: E402,F401 — 导入失败即语法/依赖链错误
from dilipa.gui import _detect_kind  # noqa: E402
from dilipa.cli import _scan_one  # noqa: E402
from dilipa.pe_scan import scan_pe  # noqa: E402

_NOTEPAD = Path(r"C:\Windows\System32\notepad.exe")


def test_detect_kind():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        elf = Path(td) / "a.bin"
        elf.write_bytes(b"\x7fELF" + b"\x00" * 60)
        assert _detect_kind(str(elf)) == "elf"

        pe = Path(td) / "b.bin"
        pe.write_bytes(b"MZ" + b"\x00" * 60)
        assert _detect_kind(str(pe)) == "pe"

        other = Path(td) / "c.txt"
        other.write_bytes(b"hello world")
        assert _detect_kind(str(other)) is None

        assert _detect_kind(str(Path(td) / "missing")) is None


def test_scan_one_with_instructions_contract():
    """GUI 反汇编视图依赖: 指令带 addr/mnemonic/op_str/section."""
    fx = ROOT / "samples" / "test-minimal.elf"
    if not fx.exists():
        import subprocess
        subprocess.run([sys.executable, str(ROOT / "scripts" / "make_test_elf.py"), str(fx)],
                       cwd=str(ROOT), check=True, capture_output=True, text=True)

    report = _scan_one(str(fx), with_instructions=True)
    insns = report.get("_instructions")
    assert insns, "with_instructions=True 应返回指令流"
    for ins in insns[:20]:
        assert set(("addr", "mnemonic", "op_str", "section")) <= set(ins), ins

    # 默认不返回 _instructions, 避免污染 JSON 报告
    plain = _scan_one(str(fx))
    assert "_instructions" not in plain


def test_scan_pe_with_instructions_contract():
    if not _NOTEPAD.exists():
        return
    report = scan_pe(str(_NOTEPAD), with_instructions=True)
    insns = report.get("_instructions")
    assert insns and len(insns) > 1000
    assert all(ins.get("section") == ".text" for ins in insns[:50])
    assert "_instructions" not in scan_pe(str(_NOTEPAD))
