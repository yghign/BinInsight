"""-fno-plt 间接调用解析测试（call qword ptr [rip+disp] → 查 GOT 名称）.

fixture `samples/noplt-target.elf`: 无 .plt, .text 里 3 处 `ff 15` (call [rip+disp])
分别读 3 个 GOT 槽 (strcpy/printf/strcat), 由 .rela.dyn 的 R_X86_64_GLOB_DAT(6) 填名.
旧实现在这里 call 总数=0（间接调用全被跳过）; 修复后应解析出 3 个并识别 strcpy/strcat 危险.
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


def _ensure_fixture() -> Path:
    fx = ROOT / "samples" / "noplt-target.elf"
    if not fx.exists():
        subprocess.run([sys.executable, str(ROOT / "scripts" / "make_noplt_elf.py"), str(fx)],
                       cwd=str(ROOT), check=True, capture_output=True, text=True)
    return fx


def _analyze(path: Path, pm):
    info = parse_elf(str(path))
    code = _read_text_section(str(path), info)
    return disassemble(code, info.text_vaddr or 0, info.arch, info.bits, pltmap=pm, endian=info.endian)


def test_noplt_calls_resolved():
    fx = _ensure_fixture()
    info = parse_elf(str(fx))
    code = _read_text_section(str(fx), info)
    pm = build_plt_map(str(fx))

    # 真实路径 (pwntools 优先) 与回退路径都要能建出 GOT 名称
    assert pm.got_to_name, "build_plt_map 未建出任何 got_to_name"
    pm_fb = _build_by_pyelftools(fx)
    assert len(pm_fb.got_to_name) >= 3, f"pyelftools 回退 GOT 名称不足: {len(pm_fb.got_to_name)}"

    res = _analyze(fx, pm_fb) if not pm.got_to_name else _analyze(fx, pm)
    # 3 处 ff 15 → 3 个可解析 call（旧实现为 0）
    assert len(res.call_sites) == 3, f"call 总数应为 3, 实得 {len(res.call_sites)}"
    # 与 .text 里 ff 15 数量级相符
    ff15 = sum(1 for i in range(len(code) - 1) if code[i] == 0xFF and code[i + 1] == 0x15)
    assert ff15 == 3 and len(res.call_sites) == ff15, f"ff15={ff15} vs calls={len(res.call_sites)}"

    funcs = {c.target_func for c in res.call_sites}
    assert {"strcpy", "printf", "strcat"} <= funcs, f"解析出的函数名不全: {funcs}"
    # 全部走 @got
    assert all(c.target_plt.endswith("@got") for c in res.call_sites), "应全部标记为 @got"


def test_noplt_dangerous_detected():
    fx = _ensure_fixture()
    pm = build_plt_map(str(fx))
    if not pm.got_to_name:
        pm = _build_by_pyelftools(fx)
    res = _analyze(fx, pm)
    strcpy_calls = [c for c in res.call_sites if c.target_func == "strcpy"]
    assert strcpy_calls, "未识别出 strcpy 调用"
    assert strcpy_calls[0].is_dangerous, "strcpy 未被标记为危险"
    assert strcpy_calls[0].risk_level != "none", "strcpy 的 risk 字段应有值（lea rdi,[rbp-0x20] → high）"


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
