"""T2 · wrapper 字节模板的自检（capstone 逐条比对）+ 篡改必须抛异常。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dilipa.wrapper import (
    WrapperSpec, build_guard_wrapper, verify_wrapper_encoding,
    capacity_from_wrapper, MAX_WRAPPER_BYTES, WrapperError,
)


def test_length_and_imm_for_caps():
    for cap in (16, 32, 64):
        code = build_guard_wrapper(WrapperSpec(func="strcpy", capacity=cap))
        assert 1 <= len(code) <= MAX_WRAPPER_BYTES, f"cap={cap} 长度 {len(code)} 越界"
        assert capacity_from_wrapper(code) == cap, f"cap={cap} imm 不符"
        # 正确字节再跑一次显式自检，应通过
        verify_wrapper_encoding(code, WrapperSpec(func="strcpy", capacity=cap))


def test_tamper_one_byte_raises():
    good = bytearray(build_guard_wrapper(WrapperSpec(func="strcpy", capacity=16)))
    bad = bytearray(good)
    bad[0] = 0x90   # mov rax,rdi → nop
    try:
        verify_wrapper_encoding(bytes(bad), WrapperSpec(func="strcpy", capacity=16))
    except WrapperError:
        return
    raise AssertionError("篡改 1 字节后未抛 WrapperError — 自检失效")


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
