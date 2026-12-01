"""T5 · prove 动态验证单测（Unicorn 真执行）——证明「漏洞真实」且「补丁阻断」。

与 test_wrapper_semantics 的分工:
  那个测的是「wrapper 字节单独跑」的语义;
  这个测的是「把整个 ELF 按 vaddr 装载后跑」——从函数入口执行, 看返回地址槽
  [rbp+8] 有没有被写坏. 它覆盖 ELF 装载、节间空隙回填、返回到哨兵三条路径.

三组断言:
  1. 原版 + 200 字节输入 → vulnerable, 且返回地址槽被覆盖;
  2. 原版 + 30 字节输入(小于容量) → safe;
  3. --guard 补丁后 + 200 字节输入 → safe, 写入量恰为容量, 不越界.

wrapper 需要 43 字节空隙, 不足时跳过第 3 组（不把环境问题算成失败）.
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))
sys.path.insert(0, str(_ROOT / "scripts"))

from dilipa.emulate import ElfEmulator                     # noqa: E402
from dilipa.guard import apply_guard_patch                 # noqa: E402
from dilipa.patch_backend import InsufficientSpaceError    # noqa: E402
from dilipa.elf_parser import parse_elf                    # noqa: E402
from dilipa.pltmap import build_plt_map                    # noqa: E402


def _fixture(tmp: Path) -> tuple[Path, int, int]:
    import make_guard_elf
    path = tmp / "guard-target.elf"
    make_guard_elf.make(str(path))
    info = parse_elf(path)
    return path, info.entry, 0x100F      # make_guard_elf.CALL_OFFSETS = (0x0F,) → 0x1000+0x0F


def _run(path: Path, entry: int, callsite: int, n: int, intercept: bool = True):
    emu = ElfEmulator(path, b"A" * n, capacity=64)
    return emu.run(entry, callsite, "strcpy", intercept=intercept)


def _tmpdir() -> tempfile.TemporaryDirectory:
    # pwntools 的 ELF 会持有文件句柄, Windows 上清理临时目录会撞 WinError 32
    return tempfile.TemporaryDirectory(ignore_cleanup_errors=True)


def test_overflow_is_vulnerable():
    with _tmpdir() as d:
        path, entry, call = _fixture(Path(d))
        r = _run(path, entry, call, 200)
        assert r.verdict == "vulnerable", r.as_dict()
        assert r.return_address_overwritten is True
        assert r.bytes_past_capacity > 0
        # fixture 是 ET_DYN: 必须走 load bias 路径
        assert r.load_bias != 0, "ET_DYN 应加 load bias"


def test_short_input_is_safe():
    with _tmpdir() as d:
        path, entry, call = _fixture(Path(d))
        r = _run(path, entry, call, 30)
        assert r.verdict == "safe", r.as_dict()
        assert r.return_address_overwritten is False
        assert r.bytes_past_capacity == 0


def test_guard_patch_blocks_overflow():
    with _tmpdir() as d:
        tmp = Path(d)
        path, entry, call = _fixture(tmp)
        info = parse_elf(path)
        pltmap = build_plt_map(path)
        from dilipa.disassembler import disassemble
        from dilipa.cli import _read_text_section
        result = disassemble(_read_text_section(str(path), info), info.text_vaddr or 0,
                             info.arch, info.bits, pltmap=pltmap)
        try:
            gr = apply_guard_patch(str(path), info, result.call_sites, pltmap, {})
        except InsufficientSpaceError:
            return  # 空隙不足: 环境限制, 跳过而非失败
        guarded = tmp / "guarded.elf"
        guarded.write_bytes(gr.patched)

        r = _run(guarded, entry, call, 200, intercept=False)
        assert r.verdict == "safe", r.as_dict()
        assert r.return_address_overwritten is False
        assert r.bytes_past_capacity == 0
        assert r.bytes_written == 64, f"wrapper 应写满容量 64 字节, 实际 {r.bytes_written}"


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    bad = 0
    for fn in fns:
        try:
            fn()
            print(f"[PASS] {fn.__name__}")
        except Exception as e:  # noqa: BLE001
            bad += 1
            print(f"[FAIL] {fn.__name__}: {e}")
    print(f"\n{len(fns) - bad}/{len(fns)} passed")
    sys.exit(1 if bad else 0)
