"""全可执行段扫描测试 (A1) —— 段枚举与地址定位."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from elftools.elf.elffile import ELFFile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dilipa.elf_parser import parse_elf, exec_section_of


def _ensure(name: str, script: str) -> Path:
    fx = ROOT / "samples" / name
    if not fx.exists():
        subprocess.run([sys.executable, str(ROOT / "scripts" / script), str(fx)],
                       cwd=str(ROOT), check=True, capture_output=True, text=True)
    return fx


def test_exec_sections_cover_all_shf_execinstr():
    """exec_sections 必须覆盖全部 SHF_EXECINSTR 的 PROGBITS 段, 不能漏 .init/.fini."""
    fx = _ensure("test-minimal.elf", "make_test_elf.py")
    info = parse_elf(fx)

    with fx.open("rb") as f:
        elf = ELFFile(f)
        expected = {
            sec.name for sec in elf.iter_sections()
            if (int(sec["sh_flags"]) & 0x4)
            and str(sec["sh_type"]) == "SHT_PROGBITS"
            and int(sec["sh_size"]) > 0
        }
    got = {s.name for s in info.exec_sections}

    assert ".text" in got, got
    assert got == expected, f"段枚举不一致: got={got}, expected={expected}"


def test_exec_section_of_half_open_range():
    """地址定位用半开区间 [vaddr, vaddr+size)."""
    fx = _ensure("test-minimal.elf", "make_test_elf.py")
    info = parse_elf(fx)
    assert info.exec_sections, "样本应至少有一个可执行段"

    seg = info.exec_sections[0]
    assert exec_section_of(info, seg.vaddr) is not None
    assert exec_section_of(info, seg.vaddr + seg.size - 1) is not None
    # 段尾地址属于下一段或不属于任何段
    tail = exec_section_of(info, seg.vaddr + seg.size)
    assert tail is None or tail.vaddr == seg.vaddr + seg.size
    # 明显越界
    assert exec_section_of(info, 0x1) is None


def test_scan_one_reports_section_and_offset():
    """扫描结果里每个 call 都要带 section 与 file_offset (SARIF 依赖)."""
    fx = _ensure("test-minimal.elf", "make_test_elf.py")
    from dilipa.cli import _scan_one

    report = _scan_one(str(fx))
    assert report["scanned_sections"], "应记录扫描过的段"
    for c in report["calls"]:
        assert "section" in c and c["section"], c
        assert "file_offset" in c and isinstance(c["file_offset"], int), c
        # file_offset 必须落在该段的文件区间内
        sec = next(s for s in parse_elf(fx).exec_sections if s.name == c["section"])
        assert sec.offset <= c["file_offset"] < sec.offset + sec.size, c
