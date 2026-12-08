"""PE 最小扫描原型测试 (A5).

不依赖 pefile: 解析层是自写的 struct 读取. 完整扫描用系统 PE 验证,
找不到系统样本时该条测试自动跳过 (不把环境缺失算成失败).
"""
from __future__ import annotations

import struct
import sys
import tempfile
from pathlib import Path

from capstone import Cs, CS_ARCH_X86, CS_MODE_32, CS_MODE_64

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dilipa.pe_parser import parse_pe, PeFormatError
from dilipa.pe_scan import _mem_call_target, scan_pe, demangle_msvc

_NOTEPAD = Path(r"C:\Windows\System32\notepad.exe")
_NOTEPAD32 = Path(r"C:\Windows\SysWOW64\notepad.exe")


def _disasm_one(code: bytes, bits: int, addr: int):
    md = Cs(CS_ARCH_X86, CS_MODE_64 if bits == 64 else CS_MODE_32)
    md.detail = True
    return next(md.disasm(code, addr))


def test_mem_call_target_rip_relative():
    """x86-64: call qword ptr [rip + disp] → 目标 = 下一条指令地址 + disp."""
    insn = _disasm_one(bytes.fromhex("ff1500000000"), 64, 0x1000)
    assert insn.mnemonic == "call"
    assert _mem_call_target(insn, 64) == 0x1000 + insn.size


def test_mem_call_target_absolute_32():
    """i386: call dword ptr [0x402000] → 绝对地址."""
    insn = _disasm_one(bytes.fromhex("ff150020 4000".replace(" ", "")), 32, 0x1000)
    assert insn.mnemonic == "call"
    assert _mem_call_target(insn, 32) == 0x402000


def test_mem_call_target_register_indirect_none():
    """call rax 这类寄存器间接调用静态不可解, 必须返回 None."""
    insn = _disasm_one(bytes.fromhex("ffd0"), 64, 0x1000)   # call rax
    assert _mem_call_target(insn, 64) is None


def test_parse_pe_rejects_non_pe():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        bad = Path(td) / "bad.bin"
        bad.write_bytes(b"MZ" + b"\x00" * 62)     # 有 MZ 但没有 PE 签名
        try:
            parse_pe(bad)
        except PeFormatError:
            return
        raise AssertionError("非 PE 应抛 PeFormatError")


def test_parse_pe_rejects_non_mz():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        bad = Path(td) / "elf.bin"
        bad.write_bytes(b"\x7fELF" + b"\x00" * 60)
        try:
            parse_pe(bad)
        except PeFormatError:
            return
        raise AssertionError("非 MZ 应抛 PeFormatError")


def test_scan_system_pe_64():
    if not _NOTEPAD.exists():
        return
    rep = scan_pe(str(_NOTEPAD))
    assert rep["arch"] == "x86-64" and rep["bits"] == 64
    assert rep["import_count"] > 50, rep["import_count"]
    assert rep["iat_slots"] > 0
    assert rep["instruction_count"] > 1000, rep["instruction_count"]
    assert rep["calls"], "应识别到对 IAT 的调用"
    assert ".text" in rep["scanned_sections"]
    # 危险条目必须带 CWE 与替代建议
    for d in rep["dangerous"]:
        assert d["is_dangerous"] and d["cwe"] and d["safe_alt"], d
    # 每条 call 的 file_offset 必须落在对应段的区间内
    info = parse_pe(str(_NOTEPAD))
    by_name = {s.name: s for s in info.sections}
    for c in rep["calls"]:
        sec = by_name[c["section"]]
        assert sec.raw_offset <= c["file_offset"] < sec.raw_offset + sec.raw_size, c


def test_scan_system_pe_32():
    if not _NOTEPAD32.exists():
        return
    rep = scan_pe(str(_NOTEPAD32))
    assert rep["bits"] == 32, rep
    assert rep["import_count"] > 50
    assert rep["calls"], "32 位样本也应识别到导入调用"


def test_dotnet_flag_detected():
    """.NET 程序的 DataDirectory[14] 非零, 必须标记 dotnet, 避免用户误以为扫描失败."""
    net = Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\AddInUtil.exe")
    if not net.exists():
        return
    info = parse_pe(str(net))
    assert info.is_dotnet is True, info
    rep = scan_pe(str(net))
    assert rep["dotnet"] is True


def test_dotnet_flag_false_for_native():
    if not _NOTEPAD.exists():
        return
    info = parse_pe(str(_NOTEPAD))
    assert info.is_dotnet is False
    assert scan_pe(str(_NOTEPAD))["dotnet"] is False


def test_demangle_msvc():
    """C++ 修饰名应还原成可读签名; 非修饰名保持原样."""
    if sys.platform != "win32":
        return
    assert demangle_msvc("CreateFileW") == "CreateFileW"

    d = demangle_msvc("??0QString@@QEAA@PEBD@Z")
    assert "QString::QString" in d, d
    assert "public:" not in d, d          # 冗余访问修饰前缀已去掉
    assert "__ptr64" not in d, d

    d2 = demangle_msvc("?isEmpty@QString@@QEBA_NXZ")
    assert "QString::isEmpty" in d2, d2


def test_scan_pe_provides_display_name():
    """scan_pe 的每条 call 都要带 target_func_display (GUI/HTML 展示用)."""
    if not _NOTEPAD.exists():
        return
    rep = scan_pe(str(_NOTEPAD))
    assert rep["calls"]
    for c in rep["calls"][:50]:
        assert "target_func_display" in c, c
        assert c["target_func_display"]
