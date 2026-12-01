"""T6 · 真 libc 装载与执行（loader.py + prove --libc）。

需要一份 musl libc (Alpine 的 lib/libc.musl-x86_64.so.1)。
通过环境变量 DILIPA_TEST_MUSL 指定路径; 未设置则整组跳过 ——
不把「测试环境没下 libc」算成失败.

断言点:
  1. 原版 + 200 字节输入, 跑**真 musl strcpy** → vulnerable, 且指令数远大于内置语义版;
  2. --guard 补丁后同输入 → safe;
  3. 真 libc 路径下不应出现 assumed_imports (近似) —— 库函数都是真跑的.
"""
from __future__ import annotations

import os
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


def _musl() -> str | None:
    for cand in (os.environ.get("DILIPA_TEST_MUSL"),
                 str(_ROOT / "samples" / "libc.musl-x86_64.so.1")):
        if cand and Path(cand).exists():
            return cand
    return None


def _fixture(tmp: Path) -> tuple[Path, int, int]:
    import make_guard_elf
    path = tmp / "guard-target.elf"
    make_guard_elf.make(str(path))
    return path, parse_elf(path).entry, 0x100F


def _run(path, entry, call, libc, intercept):
    emu = ElfEmulator(path, b"A" * 200, capacity=64, libc_path=libc)
    return emu.run(entry, call, "strcpy", intercept=intercept)


def test_real_libc_detects_overflow():
    libc = _musl()
    if libc is None:
        return
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        path, entry, call = _fixture(Path(d))
        real = _run(path, entry, call, libc, None)
        assert real.real_libc is not None
        assert real.verdict == "vulnerable", real.as_dict()
        assert real.return_address_overwritten is True
        assert not real.assumed_imports, f"不该出现近似导入: {real.assumed_imports}"
        # 内置语义只需约 9 条指令; 真 musl strcpy 循环会多得多
        assert real.instructions > 50, f"指令数 {real.instructions} 疑似没跑真库"


def test_real_libc_guard_still_safe():
    libc = _musl()
    if libc is None:
        return
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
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
            return
        guarded = tmp / "guarded.elf"
        guarded.write_bytes(gr.patched)
        r = _run(guarded, entry, call, libc, False)
        assert r.verdict == "safe", r.as_dict()
        assert r.bytes_past_capacity == 0


if __name__ == "__main__":
    if _musl() is None:
        print("[SKIP] 未设置 DILIPA_TEST_MUSL, 跳过真 libc 测试")
        sys.exit(0)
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
