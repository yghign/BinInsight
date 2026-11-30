"""CET 风格 fixture 测试：`.plt.sec` 每项 `endbr64; jmp [rip+got]`，call 跳 entry 起点。

验证 pltmap 的双登记：entry 起点(endbr64, entry) 与 jmp 地址(entry+4) 都解析成同一函数名，
且 call 跳到 entry 起点能被解析（修复前 pwntools 只记 jmp 地址 → call 差 4 字节解析不到）。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dilipa.elf_parser import parse_elf
from dilipa.pltmap import build_plt_map, _build_by_pyelftools
from dilipa.cli import _read_text_section
from dilipa.disassembler import disassemble

# fixture 布局: .plt.sec 起始 0x1100, 每项 16 字节; entry=endbr64 起点, entry+4=jmp
_ENTRY_STRCPY = 0x1100
_JMP_STRCPY = 0x1104
_ENTRY_PRINTF = 0x1110
_JMP_PRINTF = 0x1114


def _ensure() -> Path:
    fx = ROOT / "samples" / "cet-target.elf"
    if not fx.exists():
        subprocess.run([sys.executable, str(ROOT / "scripts" / "make_cet_elf.py"), str(fx)],
                       cwd=str(ROOT), check=True, capture_output=True, text=True)
    return fx


def test_cet_dual_registration_both_paths():
    fx = _ensure()
    for label, pm in (("build_plt_map", build_plt_map(str(fx))),
                      ("pyelftools", _build_by_pyelftools(fx))):
        # entry 起点(endbr64) 与 jmp 地址都登记成同名
        assert pm.stub_to_name.get(_ENTRY_STRCPY) == "strcpy", f"{label}: entry 起点未登记"
        assert pm.stub_to_name.get(_JMP_STRCPY) == "strcpy", f"{label}: jmp 地址未登记"
        assert pm.stub_to_name.get(_ENTRY_PRINTF) == "printf", f"{label}: printf entry 未登记"
        assert pm.stub_to_name.get(_JMP_PRINTF) == "printf", f"{label}: printf jmp 未登记"


def test_cet_calls_resolved_at_entry_start():
    fx = _ensure()
    info = parse_elf(str(fx))
    code = _read_text_section(str(fx), info)
    pm = build_plt_map(str(fx))
    res = disassemble(code, info.text_vaddr or 0, info.arch, info.bits, pltmap=pm, endian=info.endian)
    assert len(res.call_sites) == 3, f"应解析出 3 处 call, 实得 {len(res.call_sites)}"
    funcs = {c.target_func for c in res.call_sites}
    assert {"strcpy", "printf", "strcat"} <= funcs, f"函数名不全: {funcs}"


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    for fn in fns:
        try:
            fn()
            print(f"[PASS] {fn.__name__}")
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(f"[FAIL] {fn.__name__}: {e}")
    print(f"\n{len(fns) - failed}/{len(fns)} passed")
    sys.exit(1 if failed else 0)
