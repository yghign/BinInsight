"""有界拷贝 wrapper 模板（--guard 的核心）.

在已加载 RE 空隙里注入一个**纯手写、零外部调用**的 x86-64 有界拷贝函数，
再把原 `call strcpy@plt` 改指它。语义等价于：

    strncpy(dst, src, CAP-1); dst[CAP-1] = '\\0';   // 并返回 dst

为什么零外部调用（而非「先调 strlen 再调 strcpy」）：
  1. 体积：约 43 字节，能塞进极小的 section 间空隙（实测样本最大单段 71 字节）；
  2. 栈对齐：wrapper 内不发生任何 call → `movaps` 16 字节对齐问题从根上消失；
  3. 符号依赖：不要求目标 ELF 导入 strlen/strncpy，兼容性最大。

寄存器约定（SysV x86-64 调用约定）：
  入口：rdi=dst, rsi=src
  出口：rax=dst（与原 strcpy 返回值一致）
  只改写 rdx(循环下标) / rcx(容量) / r8(字节临时) —— 三者都是 caller-saved，
  原 strcpy 本来也会破坏它们，故 ABI 合法。rdi/rsi 全程只读不改（自然保持）。

容量以 `mov ecx, imm32` 在注入时固化为立即数；这是唯一随 CAP 变化的字节。

指令编码全部手写（与项目其它模块风格一致），并在 `verify_wrapper_encoding`
里用 capstone 反汇编回来逐条断言助记符/操作数/长度——**绝不产出未自检的字节**。
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Optional

import capstone as _cs
from capstone import Cs, CS_ARCH_X86, CS_MODE_64


# 批 0 唯一实现的模板标识
TEMPLATE_BOUNDED_COPY = "bounded_copy"

# 注入块内 `mov ecx, imm32` 的位置（用于 verify 的容量一致性核对）：
#   偏移 0: mov rax, rdi (3)  偏移 3: xor edx, edx (2)  偏移 5: mov ecx, imm32 (b9 + 4)
MOV_ECX_OPCODE_OFFSET = 5
CAPACITY_IMM_OFFSET = 6      # imm32 起始
CAPACITY_IMM_END = 10

MAX_WRAPPER_BYTES = 64       # 硬约束：真实二进制空隙普遍很小


class WrapperError(RuntimeError):
    """wrapper 生成 / 自检失败."""


@dataclass(frozen=True)
class WrapperSpec:
    """一个有界拷贝 wrapper 的参数.

    批 0 只支持 func='strcpy'、dst_reg='rdi'、src_reg='rsi'、on_overflow='truncate'。
    加 strcat 等时只加一个模板分支，不改调用方。
    """

    func: str                      # 'strcpy' | ...（批 0 仅 strcpy）
    capacity: int                  # 静态确认的缓冲区容量（写入 mov ecx, imm32）
    dst_reg: str = "rdi"           # 目标参数寄存器（SysV 第 1 参）
    src_reg: str = "rsi"           # 源参数寄存器（SysV 第 2 参）
    on_overflow: str = "truncate"  # 'truncate'（批 0 唯一实现）


# 每个模板的「期望反汇编序列」：(mnemonic, 归一化 op_str, size)。op_str 去掉空白后比较。
# 跳转目标为绝对地址（与 CAP 无关，因为 imm32 恒为 4 字节，各偏移固定）。
_EXPECTED_SEQUENCE: list[tuple[str, str, int]] = [
    ("mov",   "rax,rdi",              3),
    ("xor",   "edx,edx",              2),
    ("mov",   "ecx,{cap}",            5),   # {cap} 在比较时展开为 hex
    ("lea",   "r8d,[rdx+1]",          4),
    ("cmp",   "r8d,ecx",              3),
    ("jae",   "0x26",                 2),
    ("movzx", "r8d,byteptr[rsi+rdx]", 5),
    ("test",  "r8b,r8b",              3),
    ("je",    "0x26",                 2),
    ("mov",   "byteptr[rdi+rdx],r8b", 4),
    ("inc",   "rdx",                  3),
    ("jmp",   "0xa",                  2),
    ("mov",   "byteptr[rdi+rdx],0",   4),
    ("ret",   "",                     1),
]


def _norm(op_str: str) -> str:
    """归一化 capstone 的 op_str：去掉所有空白，便于稳定比较。"""
    return "".join(op_str.split()).lower()


def _num_ok(tok: str) -> Optional[int]:
    """若 token 是整数（0xNN 或十进制）返回其值，否则 None。"""
    try:
        return int(tok, 0)
    except (TypeError, ValueError):
        return None


def _tokens_match(got_op: str, exp_op: str) -> bool:
    """逐操作数比较：字符串（去空白后）相等，或两者都是数值且数值相等。

    解决 capstone 对立即数的格式化差异：小立即数按十进制打印（`8`），
    大的按十六进制（`0x40`）——与模板里 `0x8`/`0x40` 的写法需按数值等价比较。
    """
    got = [t.strip() for t in got_op.split(",")]
    exp = [t.strip() for t in exp_op.split(",")]
    if len(got) != len(exp):
        return False
    for g, e in zip(got, exp):
        if _norm(g) == _norm(e):
            continue
        gv, ev = _num_ok(g), _num_ok(e)
        if gv is not None and ev is not None and gv == ev:
            continue
        return False
    return True


def _check_spec(spec: WrapperSpec) -> None:
    if spec.func != "strcpy":
        raise WrapperError(
            f"批 0 只实现 strcpy 的有界拷贝模板，收到 func={spec.func!r}。"
            "strcat/sprintf 等需先补模板（可变参数/语义不同）。"
        )
    if spec.dst_reg not in ("rdi", "edi"):
        raise WrapperError(f"批 0 只支持 dst_reg=rdi，收到 {spec.dst_reg!r}")
    if spec.src_reg not in ("rsi", "esi"):
        raise WrapperError(f"批 0 只支持 src_reg=rsi，收到 {spec.src_reg!r}")
    if spec.on_overflow != "truncate":
        raise WrapperError(f"批 0 只支持 on_overflow='truncate'，收到 {spec.on_overflow!r}")
    if not isinstance(spec.capacity, int) or spec.capacity < 1:
        raise WrapperError(f"capacity 必须是 ≥1 的整数，收到 {spec.capacity!r}")
    if spec.capacity > 0xFFFFFFFF:
        raise WrapperError(f"capacity {spec.capacity} 超出 imm32 表示范围")


def build_guard_wrapper(spec: WrapperSpec) -> bytes:
    """生成有界拷贝 wrapper 机器码（x86-64，≤64 字节）。

    生成后立即调用 `verify_wrapper_encoding` 做 capstone 反汇编自检；
    任何不一致直接抛异常——调用方拿到的永远是已校验的字节。
    """
    _check_spec(spec)
    cap = spec.capacity

    b = bytearray()
    b += b"\x48\x89\xf8"                       # mov rax, rdi        (rax = dst, 返回值)
    b += b"\x31\xd2"                           # xor edx, edx        (i = 0)
    b += b"\xb9" + struct.pack("<I", cap)      # mov ecx, imm32      (cap)
    loop_off = len(b)
    b += b"\x44\x8d\x42\x01"                   # lea r8d, [rdx+1]    (i+1)
    b += b"\x41\x39\xc8"                       # cmp r8d, ecx        ((i+1) vs cap)
    jae_off = len(b)
    b += b"\x73\x00"                           # jae .term
    b += b"\x44\x0f\xb6\x04\x16"               # movzx r8d, byte [rsi+rdx]  (src[i])
    b += b"\x45\x84\xc0"                       # test r8b, r8b
    je_off = len(b)
    b += b"\x74\x00"                           # je .term
    b += b"\x44\x88\x04\x17"                   # mov byte [rdi+rdx], r8b    (dst[i]=src[i])
    b += b"\x48\xff\xc2"                       # inc rdx
    jmp_off = len(b)
    b += b"\xeb\x00"                           # jmp .loop
    term_off = len(b)
    b += b"\xc6\x04\x17\x00"                   # mov byte [rdi+rdx], 0      (dst[i]=0)
    b += b"\xc3"                               # ret

    # 回填三条短跳转的 rel8 位移
    b[jae_off + 1] = (term_off - (jae_off + 2)) & 0xFF
    b[je_off + 1] = (term_off - (je_off + 2)) & 0xFF
    b[jmp_off + 1] = (loop_off - (jmp_off + 2)) & 0xFF

    code = bytes(b)
    if len(code) > MAX_WRAPPER_BYTES:
        raise WrapperError(
            f"wrapper 长 {len(code)} 字节，超过硬上限 {MAX_WRAPPER_BYTES}。"
            "真实二进制空隙普遍很小，超限即不可用。"
        )
    # 生成即自检：不一致就抛异常，绝不返回未校验字节
    verify_wrapper_encoding(code, spec)
    return code


def verify_wrapper_encoding(code: bytes, spec: WrapperSpec) -> None:
    """用 capstone 反汇编 code，逐条断言助记符/操作数/长度与模板预期一致。

    任何一条不符（含长度、助记符、操作数、指令条数）立即抛 WrapperError。
    这是「手写机器码」的安全闸门：模板一次写对后固化，后续只改 imm32。
    """
    md = Cs(CS_ARCH_X86, CS_MODE_64)
    md.detail = False
    insns = list(md.disasm(code, 0))
    if not insns:
        raise WrapperError("capstone 未能反汇编 wrapper 字节（可能为空或非法序列）")

    cap_str = hex(spec.capacity)
    expected = [(m, s.format(cap=cap_str) if "{cap}" in s else s, n) for m, s, n in _EXPECTED_SEQUENCE]

    if len(insns) != len(expected):
        got = [(i.mnemonic, _norm(i.op_str), i.size) for i in insns]
        raise WrapperError(
            f"wrapper 指令条数不符：预期 {len(expected)} 条，capstone 解出 {len(insns)} 条。"
            f" 实际序列={got}"
        )

    for idx, (ins, (exp_mn, exp_op, exp_sz)) in enumerate(zip(insns, expected)):
        got_mn = ins.mnemonic.lower()
        if got_mn != exp_mn or ins.size != exp_sz or not _tokens_match(ins.op_str, exp_op):
            raise WrapperError(
                f"wrapper 第 {idx} 条指令不符：预期 ({exp_mn!r}, {exp_op!r}, {exp_sz})，"
                f"实得 ({got_mn!r}, {_norm(ins.op_str)!r}, {ins.size})。"
                "手写字节写错了——拒绝产出。"
            )


def wrapper_length(spec: WrapperSpec) -> int:
    """便捷函数：返回该 spec 的 wrapper 字节数（不构造字节，仅供预算空间）。"""
    # 当前模板长度固定 43；改模板时同步更新。这里实算，避免硬编码漂移。
    return len(build_guard_wrapper(spec))


def capacity_from_wrapper(code: bytes, spec_hint: Optional[WrapperSpec] = None) -> Optional[int]:
    """从一段 wrapper 字节里读出 `mov ecx, imm32` 的 imm（容量）。

    用于 verify 的容量一致性核对：调用方从**补丁后的文件**读出 wrapper 字节，
    再用本函数取 imm，和报告里的 capacity 比对，从而抓出「报告 64、字节里却是别的」错位。
    """
    if len(code) < CAPACITY_IMM_END:
        return None
    if code[MOV_ECX_OPCODE_OFFSET] != 0xB9:
        return None
    return struct.unpack_from("<I", code, CAPACITY_IMM_OFFSET)[0]
