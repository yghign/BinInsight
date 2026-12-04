"""栈缓冲区容量静态分析（--guard 的前置：先确认容量，才谈得上按容量截断）.

背景: 现有 `disassembler.py` 的内联启发式只认 `lea rdi, [rbp-X]` 一种形态
(`_BUF_RBP_RE`)。但真实 gcc -O0 更常见的是:

    lea  rax, [rbp-0x40]     ; 先把缓冲区地址算进临时寄存器
    mov  rdi, rax            ; 再搬到第 1 参数寄存器
    call strcpy@plt

这种「寄存器中转」形态旧启发式匹配不到 → 容量丢失 → 无法安全注入。
本模块用**寄存器追踪**补上这一分支，并加一条保守约束: 缓冲区偏移 X 必须
`<= frame_size`——否则说明 X 未必是真实容量（后面可能还有别的局部变量/对齐，
X 会高估），必须判 `capacity-inconsistent` 并拒绝，**绝不高估**。

术语: 「容量」= 第一参数寄存器（x86-64 为 rdi）指向的栈缓冲区可用字节数 `X`。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

import capstone as _cs
from capstone import Cs, CS_ARCH_X86, CS_MODE_32, CS_MODE_64

# sub rsp, 0x40  (x86)
_SP_ONLY_RE = re.compile(r"^(?:r|e)?sp,\s*(?:#)?0x([0-9a-fA-F]+)$")
# lea reg, [rbp - 0x40]  / lea reg, [ebp - 0x20]
_LEA_RBP_RE = re.compile(r"^([a-z][a-z0-9]*),\s*\[(?:rbp|ebp)\s*-\s*0x([0-9a-fA-F]+)\]$")
# lea reg, [ 任意 ]  —— 命中但不是 rbp 相对 → 明确「不是栈缓冲区」
_LEA_ANY_RE = re.compile(r"^([a-z][a-z0-9]*),\s*\[")
# mov reg, reg  (两个纯寄存器)
_MOV_REG_REG_RE = re.compile(r"^([a-z][a-z0-9]*),\s*([a-z][a-z0-9]*)$")
# mov/xor/lea 的目标寄存器
_DST_REG_RE = re.compile(r"^([a-z][a-z0-9]*),\s*")


@dataclass(frozen=True)
class FrameFact:
    """某调用点第一参数缓冲区的容量分析结论."""

    capacity: Optional[int]
    source: Optional[str]        # 'heuristic'（静态分析）| 'manual'（用户 --capacity 覆盖）
    confident: bool
    reason: Optional[str]        # 'dst-not-stack' | 'capacity-unknown' | 'capacity-inconsistent'


def _is_x86(arch: str) -> bool:
    return arch.lower() in ("x86-64", "x86_64", "amd64", "i386", "x86", "386", "i686")


class X86BufferTracker:
    """逐条喂 x86-64 指令，维护「寄存器 → rbp 相对缓冲区偏移」的追踪状态。

    - `lea reg, [rbp-X]`  → 打标 reg=off=X，来源 direct-lea
    - `mov dst, src`      → 若 src 已打标则把偏移传递给 dst（寄存器中转形态）
    - `lea reg, [非 rbp]` / `mov reg, 立即数或内存` → reg 明确「不是栈缓冲区」
    """

    def __init__(self) -> None:
        self.reg_off: dict[str, int] = {}
        self.reg_unknown: set[str] = set()

    def reset(self) -> None:
        self.reg_off.clear()
        self.reg_unknown.clear()

    def feed(self, mnemonic: str, op_str: str) -> None:
        mn = mnemonic.lower()
        s = op_str.strip()

        if mn == "lea":
            m = _LEA_RBP_RE.match(s)
            if m:
                reg, off = m.group(1), int(m.group(2), 16)
                self.reg_off[reg] = off
                self.reg_unknown.discard(reg)
                return
            m2 = _LEA_ANY_RE.match(s)
            if m2:
                reg = m2.group(1)
                self.reg_off.pop(reg, None)
                self.reg_unknown.add(reg)   # lea 到非栈地址 → dst-not-stack 候选
                return
            return

        if mn == "mov":
            m = _MOV_REG_REG_RE.match(s)
            if m:
                dst, src = m.group(1), m.group(2)
                if src in ("rbp", "ebp", "rsp", "esp"):
                    # 源是帧/栈指针本身 → dst 指向帧基址，不是缓冲区
                    self.reg_off.pop(dst, None)
                    self.reg_unknown.add(dst)
                elif src in self.reg_off:
                    self.reg_off[dst] = self.reg_off[src]   # 寄存器中转传递
                    self.reg_unknown.discard(dst)
                else:
                    self.reg_off.pop(dst, None)
                    self.reg_unknown.add(dst)
                return
            mdst = _DST_REG_RE.match(s)
            if mdst:
                dst = mdst.group(1)
                self.reg_off.pop(dst, None)
                self.reg_unknown.add(dst)   # mov reg, imm/mem → 非栈缓冲区
            return

        if mn == "xor":
            m = _MOV_REG_REG_RE.match(s)
            if m and m.group(1) == m.group(2):
                # xor eax, eax 清零 → 该寄存器不再是缓冲区指针
                self.reg_off.pop(m.group(1), None)
                self.reg_unknown.add(m.group(1))
            return

    def capacity_for(self, dst_reg: str, frame_size: Optional[int]) -> FrameFact:
        reg = dst_reg.lower()
        # rdi ↔ edi (第 1 参 64/32 位别名), rsi ↔ esi 同理
        # 先查本名, 查不到再查别名 —— 不假设调用方一定传 rdi
        if reg not in self.reg_off:
            alias = {"rdi": "edi", "edi": "rdi",
                     "rsi": "esi", "esi": "rsi"}.get(reg)
            if alias and alias in self.reg_off:
                reg = alias

        if reg in self.reg_off:
            off = self.reg_off[reg]
            if off <= 0:
                return FrameFact(None, None, False, "capacity-unknown")
            if frame_size is None or off > frame_size:
                # X 超过帧大小 → 极可能高估（帧内还有别的局部变量/对齐）→ 拒绝
                return FrameFact(None, None, False, "capacity-inconsistent")
            return FrameFact(off, "heuristic", True, None)

        if reg in self.reg_unknown:
            return FrameFact(None, None, False, "dst-not-stack")
        return FrameFact(None, None, False, "capacity-unknown")


def _is_direct_call(mnemonic: str, op_str: str) -> bool:
    if mnemonic.lower() != "call":
        return False
    s = op_str.strip().lower()
    return bool(s) and "[" not in s and "ptr" not in s


def analyze_frames(
    code: bytes,
    base: int,
    arch: str = "x86-64",
    bits: int = 64,
    endian: str = "little",
) -> dict[int, FrameFact]:
    """对 .text 线性扫描，返回 {call 地址: 该处 rdi 缓冲区的容量分析}.

    只对 x86 做丰富追踪；其它架构返回空字典（由 disassembler 的既有 SP 相对启发式兜底）。
    """
    if not _is_x86(arch):
        return {}

    md = Cs(CS_ARCH_X86, CS_MODE_64 if bits == 64 else CS_MODE_32)
    md.detail = False

    tracker = X86BufferTracker()
    frame_size: Optional[int] = None
    facts: dict[int, FrameFact] = {}

    for insn in md.disasm(code, base):
        mn = insn.mnemonic
        ops = insn.op_str.strip()

        if mn == "push" and ops in ("rbp", "ebp"):
            frame_size = 0
            tracker.reset()
            continue
        if mn == "ret":
            frame_size = None
            tracker.reset()
            continue
        if mn == "sub":
            m = _SP_ONLY_RE.match(ops)
            if m:
                frame_size = int(m.group(1), 16)
                continue
        if _is_direct_call(mn, ops):
            facts[insn.address] = tracker.capacity_for("rdi", frame_size)
            continue

        tracker.feed(mn, ops)

    return facts
