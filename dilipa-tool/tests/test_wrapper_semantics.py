"""T4 · wrapper 语义单测（Unicorn 模拟）——证明「超长输入被截断、不越界」。

这是整个 --guard 方案的核心命题：注入的 wrapper 真的改变了行为（截断 + 终止符），
而不是「看起来修了」。纯 Unicorn 模拟，Windows 原生 venv 可跑，不依赖 gcc/Linux/WSL。

四组断言：
  1. 短输入（len < CAP-1）：完整拷贝 + 终止符 + rax==dst；
  2. 边界（len == CAP-1）：完整拷贝，dst[CAP-1]==0；
  3. 超长（len > CAP）：dst[0:CAP-1]==src[0:CAP-1]、dst[CAP-1]==0，且 dst 页 CAP 之后的
     哨兵 0xAA **未被写**；
  4. 栈平衡：wrapper 体内 rsp 不变（ret 前记录 == 入口 rsp）。
"""
from __future__ import annotations

import struct

import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parent.parent))

from unicorn import Uc, UC_ARCH_X86, UC_MODE_64, UC_PROT_ALL
from unicorn.x86_const import (
    UC_X86_REG_RDI, UC_X86_REG_RSI, UC_X86_REG_RSP,
    UC_X86_REG_RBP, UC_X86_REG_RAX,
)

from dilipa.wrapper import WrapperSpec, build_guard_wrapper

CODE = 0x10000
DST = 0x20000
SRC = 0x30000
STACK = 0x40000
PAGE = 0x1000
SENTINEL = 0xAA


def _run(cap: int, src_bytes: bytes, dst_probe: int = 0x80):
    """把 wrapper 跑一遍，返回 (dst 内存, rax, rsp_at_ret, entry_rsp)。"""
    wrapper = build_guard_wrapper(WrapperSpec(func="strcpy", capacity=cap))
    uc = Uc(UC_ARCH_X86, UC_MODE_64)
    for base in (CODE, DST, SRC, STACK):
        uc.mem_map(base, PAGE, UC_PROT_ALL)

    uc.mem_write(CODE, wrapper)
    uc.mem_write(SRC, src_bytes + b"\x00" * (PAGE - len(src_bytes)))
    uc.mem_write(DST, bytes([SENTINEL]) * dst_probe)   # 目标页铺满哨兵

    entry_rsp = STACK + 0x800
    ret_addr = CODE + len(wrapper)   # ret 会弹出的返回地址（=until，emu 到此停）
    uc.mem_write(entry_rsp, struct.pack("<Q", ret_addr))
    uc.reg_write(UC_X86_REG_RDI, DST)
    uc.reg_write(UC_X86_REG_RSI, SRC)
    uc.reg_write(UC_X86_REG_RSP, entry_rsp)
    uc.reg_write(UC_X86_REG_RBP, STACK + 0x900)

    # 在 ret 指令前记录 rsp（证明 wrapper 体内没动栈）
    ret_off = len(wrapper) - 1
    captured = {"rsp_at_ret": None}

    def _hook(uc_, address, size, _ud):
        if address == CODE + ret_off:
            captured["rsp_at_ret"] = uc_.reg_read(UC_X86_REG_RSP)

    from unicorn import UC_HOOK_CODE
    uc.hook_add(UC_HOOK_CODE, _hook)
    uc.emu_start(CODE, ret_addr, count=10000)

    dst = bytes(uc.mem_read(DST, dst_probe))
    rax = uc.reg_read(UC_X86_REG_RAX)
    return dst, rax, captured["rsp_at_ret"], entry_rsp


def test_short_input_full_copy():
    cap = 16
    dst, rax, _, _ = _run(cap, b"hello")
    assert dst[:5] == b"hello"
    assert dst[5] == 0x00
    assert dst[6:] == bytes([SENTINEL]) * (0x80 - 6)   # 之后未写
    assert rax == DST


def test_boundary_len_eq_cap_minus_1():
    cap = 16
    src = b"B" * (cap - 1)          # 15 个字符
    dst, rax, _, _ = _run(cap, src)
    assert dst[: cap - 1] == src
    assert dst[cap - 1] == 0x00     # 终止符恰好落在下标 CAP-1
    assert dst[cap:] == bytes([SENTINEL]) * (0x80 - cap)
    assert rax == DST


def test_overflow_truncates_and_no_overrun():
    cap = 16
    src = b"C" * 40                 # 远超容量
    dst, rax, _, _ = _run(cap, src)
    assert dst[: cap - 1] == b"C" * (cap - 1)   # 只拷 CAP-1 个
    assert dst[cap - 1] == 0x00                  # 终止符
    # 关键：dst 页 CAP 之后的哨兵一个都没被改写（不越界）
    assert dst[cap:] == bytes([SENTINEL]) * (0x80 - cap)
    assert rax == DST


def test_stack_balance_rsp_unchanged_in_body():
    cap = 32
    dst, rax, rsp_at_ret, entry_rsp = _run(cap, b"x" * 10)
    # wrapper 体内没有任何 push/sub/leave → ret 前的 rsp 必须等于入口 rsp
    assert rsp_at_ret == entry_rsp
    assert rax == DST


if __name__ == "__main__":
    # 无 pytest 时（venv 未装 pytest，且红 line 禁止 pip install）可直接运行本文件：
    #   dilipa/.venv/Scripts/python.exe tests/test_wrapper_semantics.py
    import sys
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
