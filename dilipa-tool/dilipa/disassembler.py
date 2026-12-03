"""Capstone 反汇编 + 调用指令检测 + 栈帧启发式.

调用指令按架构识别: x86 `call` / ARM `bl,blx` / ARM64 `bl` / MIPS `jal` / RISC-V `jal`.
间接调用 (call [rax] / blr x8 / jalr) 没有静态目标, 不计入调用点.

调用目标解析的两条路径:
1. 符号化文本里本来就带 "@plt" 的名字 (手工汇编 / 某些工具输出)
2. 真实 ELF: capstone 只给 `call 0x...`, 需要用 PltMap 把地址查回函数名

栈风险启发式 (自研实现, 论文只提供问题定义与分级思路):
- Stack BO LLM (JCVI 2026, 22:81) — CWE-121 的问题定义与静态预筛信号.
  该文用 Ghidra 栈区域恢复 + LLM 判定; 本项目不依赖 Ghidra, 改用函数序言
  (`sub rsp,N` / `lea rdi,[rbp-X]`) 直接估算帧大小与缓冲区容量
- BASICS (Computers & Security 2027) — 「把缓冲区容量与危险拷贝函数关联分级」的思路;
  该文的 MemStaCe 内存状态空间与模型检验未采用
"""
from __future__ import annotations
import re
from dataclasses import dataclass, field
from typing import Iterable, Optional

import capstone as _cs
from capstone import (
    Cs, CS_ARCH_X86, CS_MODE_64, CS_MODE_32,
    CS_ARCH_ARM, CS_ARCH_ARM64, CS_MODE_ARM,
    CS_MODE_LITTLE_ENDIAN, CS_MODE_BIG_ENDIAN,
    CS_ARCH_MIPS, CS_MODE_MIPS32, CS_MODE_MIPS64,
)

from .danger_funcs import DANGER_NAMES, safe_replace, cwe_of, category_of, is_prove_supported
from .pltmap import PltMap
from .stackframe import analyze_frames


class UnsupportedArchError(RuntimeError):
    """capstone 不支持的架构 (如 Xtensa) — 必须显式报错, 不能按 x86 解码出乱码."""


# 这些函数一旦在栈上被调用, 就存在栈缓冲区溢出风险
STACK_UNSAFE = {"gets", "strcpy", "strcat", "sprintf", "vsprintf", "scanf"}

# x86: sub rsp, 0x30
_SP_ONLY_RE = re.compile(r"^(?:r|e)?sp,\s*(?:#)?0x([0-9a-fA-F]+)$")
# RISC-V / ARM: addi sp, sp, -0x30 / sub sp, sp, #0x30
_SP_SP_RE = re.compile(r"^(?:r|e)?sp,\s*(?:r|e)?sp,\s*(-?)\s*(?:#)?0x([0-9a-fA-F]+)$")
# x86: lea rdi, [rbp - 0x40]
_BUF_RBP_RE = re.compile(r"(?:rdi|edi),\s*\[(?:rbp|ebp) - 0x([0-9a-fA-F]+)\]$")
# RISC-V / ARM: addi a0, sp, 0x10 / add x0, sp, #0x10 / mv a0, sp
_BUF_SP_RE = re.compile(r"^(a0|x0|r0),\s*(?:r|e)?sp(?:,\s*(?:#)?0x([0-9a-fA-F]+))?$")

# 直接调用助记符; 间接形式 (call [rax] / blr x8 / jalr) 由 _is_call 过滤
# c.jal 是 RV32 压缩指令里的直接调用, capstone 会单独输出该助记符
_CALL_MNEMONICS = {"call", "bl", "blx", "jal", "c.jal"}
_IMM_RE = re.compile(r"(-?)\s*#?(0x[0-9a-fA-F]+)")
_DEC_IMM_RE = re.compile(r"^(-?)(\d+)$")
# x86-64 -fno-plt 的间接调用: `call qword ptr [rip + 0x1234]` / `[rip - 0x10]`
# 只认 RIP 相对这一种静态可解析形态; `call rax` / `call qword ptr [rax]` 无静态目标, 仍排除
_RIP_CALL_RE = re.compile(r"^qword ptr \[rip(?:\s*([+-])\s*0x([0-9a-fA-F]+))?\]$", re.IGNORECASE)


@dataclass
class CallSite:
    address: int           # call 指令所在地址
    target_plt: str        # 目标 PLT 标签, 例如 strcpy@plt
    target_func: str       # 目标函数名, 例如 strcpy
    is_dangerous: bool
    safe_alt: Optional[str] = None
    cwe: Optional[str] = None
    target_addr: Optional[int] = None   # call 的原始目标地址 (rel32 解算结果)
    frame_size: Optional[int] = None    # 所在函数的栈帧大小
    stack_capacity: Optional[int] = None  # 第一参数指向的栈缓冲区容量
    risk_level: str = "none"            # none / medium / high
    capacity_source: Optional[str] = None   # 'heuristic'（静态分析）/ 'manual'（--capacity 覆盖）
    capacity_confident: bool = False        # 容量是否可静态确认（--guard 用它决定能否注入）
    capacity_reason: Optional[str] = None   # 不可确认时的原因: dst-not-stack / capacity-unknown / capacity-inconsistent
    category: str = "其他"                 # 所属类别: 无界拷贝 / 格式化字符串 / 命令注入 / ...
    prove_supported: bool = False          # prove 能否动态验证 (缓冲区溢出覆盖返回地址)


@dataclass
class DisasmResult:
    arch: str
    bits: int
    instructions: list[dict] = field(default_factory=list)
    call_sites: list[CallSite] = field(default_factory=list)


def _make_cs(arch: str, bits: int = 64, endian: str = "little") -> Cs:
    """按架构构造 Capstone 实例.

    capstone 支持 x86 / ARM / ARM64 / MIPS / RISC-V; 不支持 Xtensa (ESP32).
    不支持的架构必须显式报错, 否则会按 x86 解码出毫无意义的乱码.
    """
    a = arch.lower()
    endian_mode = CS_MODE_BIG_ENDIAN if endian == "big" else CS_MODE_LITTLE_ENDIAN

    if a in ("x86-64", "x86_64", "amd64"):
        md = Cs(CS_ARCH_X86, CS_MODE_64)
    elif a in ("i386", "x86", "386", "i686"):
        md = Cs(CS_ARCH_X86, CS_MODE_32)
    elif a in ("arm64", "aarch64"):
        md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    elif a == "arm":
        md = Cs(CS_ARCH_ARM, CS_MODE_ARM | endian_mode)
    elif a == "mips":
        md = Cs(CS_ARCH_MIPS, (CS_MODE_MIPS64 if bits == 64 else CS_MODE_MIPS32) | endian_mode)
    elif a in ("riscv", "risc-v", "riscv64", "riscv32"):
        riscv_arch = getattr(_cs, "CS_ARCH_RISCV", None)
        if riscv_arch is None:
            raise UnsupportedArchError("当前 capstone 版本不含 RISC-V 支持")
        riscv_mode = getattr(_cs, "CS_MODE_RISCV64" if bits == 64 else "CS_MODE_RISCV32")
        # 必须开启 C 扩展, 否则压缩指令 (c.jal / c.mv 等) 全部漏解, 导致调用点大量丢失
        riscv_mode |= getattr(_cs, "CS_MODE_RISCVC", 0)
        md = Cs(riscv_arch, riscv_mode)
    else:
        raise UnsupportedArchError(
            f"暂不支持 {arch} 架构的反汇编 (capstone 支持 x86/x64/ARM/ARM64/MIPS/RISC-V; "
            f"Xtensa 请用 Ghidra 或 radare2)"
        )
    md.detail = False
    return md


def disassemble(
    code: bytes,
    base: int,
    arch: str = "x86-64",
    bits: int = 64,
    pltmap: Optional[PltMap] = None,
    endian: str = "little",
) -> DisasmResult:
    """反汇编 code 字节流, 从 base 地址开始.

    同时扫描所有 call 指令, 识别危险函数, 并用线性扫描的栈帧状态
    估算每个调用点的缓冲区容量.
    """
    md = _make_cs(arch, bits, endian)
    result = DisasmResult(arch=arch, bits=bits)

    # 寄存器追踪的容量分析（x86 才有内容; 其它架构返回空 dict, 走下面的 SP 相对启发式）
    frame_facts = analyze_frames(code, base, arch, bits, endian)

    frame_size: Optional[int] = None
    buf_capacity: Optional[int] = None

    for insn in md.disasm(code, base):
        entry = {
            "addr": hex(insn.address),
            "mnemonic": insn.mnemonic,
            "op_str": insn.op_str,
            "size": insn.size,
            "bytes": insn.bytes.hex(),
        }
        result.instructions.append(entry)

        mnemonic = insn.mnemonic
        op_str = insn.op_str.strip()

        # ── 栈帧状态跟踪 (函数内线性近似) ──────────────────────
        if mnemonic == "push" and op_str == "rbp":
            frame_size = 0
            buf_capacity = None
        elif mnemonic == "ret":
            frame_size = None
            buf_capacity = None
        elif mnemonic in ("sub", "addi", "add", "mv"):
            m = _SP_SP_RE.match(op_str)
            if m and (mnemonic == "sub" or m.group(1) == "-"):
                # sub sp, sp, #0x30 / addi sp, sp, -0x30
                frame_size = int(m.group(2), 16)
                buf_capacity = None
            elif mnemonic == "sub" and (m2 := _SP_ONLY_RE.match(op_str)):
                # sub rsp, 0x30
                frame_size = int(m2.group(1), 16)
                buf_capacity = None
            elif mnemonic in ("addi", "add", "mv"):
                m3 = _BUF_SP_RE.match(op_str)
                if m3 and frame_size:
                    # 缓冲区起始 = sp + off, 容量近似为帧内剩余空间
                    off = int(m3.group(2), 16) if m3.group(2) else 0
                    if 0 <= off < frame_size:
                        buf_capacity = frame_size - off
        elif mnemonic == "lea":
            m = _BUF_RBP_RE.match(op_str)
            if m:
                buf_capacity = int(m.group(1), 16)

        if not _is_call(mnemonic, op_str):
            continue

        target_addr, func_name, target_label = _parse_call(op_str, insn.address, arch, pltmap, insn.size)
        if func_name is None:
            continue  # 间接调用 / 未解析目标, 不纳入危险调用列表

        # 寄存器追踪结果覆盖运行期 buf_capacity（x86 才有 fact；非 x86 为 None）
        fact = frame_facts.get(insn.address)
        cap_source: Optional[str] = None
        cap_confident = False
        cap_reason: Optional[str] = None
        if fact is not None:
            buf_capacity = fact.capacity
            cap_source = fact.source
            cap_confident = fact.confident
            cap_reason = fact.reason

        danger = func_name in DANGER_NAMES
        risk = "none"
        if danger and func_name in STACK_UNSAFE:
            # 已知栈缓冲区容量 → 高危; 容量未知但确实是危险拷贝 → 中危
            risk = "high" if buf_capacity else "medium"

        result.call_sites.append(
            CallSite(
                address=insn.address,
                target_plt=target_label,
                target_func=func_name,
                is_dangerous=danger,
                safe_alt=safe_replace(func_name) if danger else None,
                cwe=cwe_of(func_name) if danger else None,
                target_addr=target_addr,
                frame_size=frame_size,
                stack_capacity=buf_capacity,
                risk_level=risk,
                capacity_source=cap_source,
                capacity_confident=cap_confident,
                capacity_reason=cap_reason,
                category=category_of(func_name) if danger else "其他",
                prove_supported=is_prove_supported(func_name) if danger else False,
            )
        )

    return result


def _is_call(mnemonic: str, op_str: str) -> bool:
    """是否为带静态目标的直接调用.

    各架构助记符不同: x86 call / ARM bl,blx / ARM64 bl / MIPS jal / RISC-V jal.
    间接调用 (call [rax], blr x8, jalr) 与跳转 (j, b, jal zero) 一律排除.
    """
    if mnemonic.lower() not in _CALL_MNEMONICS:
        return False
    s = op_str.strip().lower()
    if not s:
        return False
    if _RIP_CALL_RE.match(s):
        return True                       # x86-64 -fno-plt: call qword ptr [rip+disp] 有静态 GOT 目标
    if "[" in s or "ptr" in s:
        return False                      # 其余间接调用 (call rax / call [rax]) 无静态目标
    if s.startswith(("zero", "x0,", "xzr")):
        return False                      # jal zero / bl xzr 是跳转, 不建立返回地址
    if _IMM_RE.search(s):
        return True
    # c.jal 的偏移可能被打印成十进制, 如 "c.jal 2"
    return mnemonic.lower() == "c.jal" and bool(_DEC_IMM_RE.match(s))


def _parse_call(
    op_str: str,
    address: int,
    arch: str,
    pltmap: Optional[PltMap],
    size: int = 0,
) -> tuple[Optional[int], Optional[str], Optional[str]]:
    """把调用操作数解成 (目标地址, 函数名, 展示标签).

    支持各架构的立即数形态:
      call 0x401030        ← x86-64 (绝对地址)
      bl #0x1080           ← ARM / ARM64 (绝对地址)
      jal 0x20             ← RISC-V / MIPS
      call strcpy@plt      ← 符号化文本 (旧路径)
      call qword ptr [rip+0x1234]  ← x86-64 -fno-plt (RIP 相对读 GOT)

    注意: capstone 的 RISC-V 后端输出的是相对偏移, 需加上当前指令地址;
    ARM 与 MIPS 输出的是绝对地址. RIP 相对寻址的基准是 **下一条指令**:
    got_addr = address + size + disp (size 为本条 call 指令长度, 通常 6).
    """
    s = op_str.strip()

    # x86-64 -fno-plt: call qword ptr [rip + disp] → 查 GOT 名称
    # 必须放在立即数解析之前: "[rip + 0x1234]" 里的 0x1234 是 disp, 不是调用目标.
    mrip = _RIP_CALL_RE.match(s)
    if mrip:
        if pltmap is None:
            return None, None, None
        try:
            disp = int(mrip.group(2), 16) if mrip.group(2) else 0
        except ValueError:
            return None, None, None
        if mrip.group(1) == "-":
            disp = -disp
        got_addr = address + size + disp
        name = pltmap.got_to_name.get(got_addr)
        if name:
            return got_addr, name, f"{name}@got"
        return got_addr, None, None        # 地址可算但 GOT 无对应符号 → 跳过(不臆测)

    if "@plt" in s:
        name = s.replace("@plt", "").strip()
        return None, name or None, s

    m = _IMM_RE.search(s)
    if m:
        try:
            val = int(m.group(2), 16)
        except ValueError:
            return None, None, None
        if m.group(1) == "-":
            val = -val
    elif _is_riscv(arch) and (md := _DEC_IMM_RE.match(s)):
        # c.jal 的偏移可能被打印成十进制
        val = int(md.group(2))
        if md.group(1) == "-":
            val = -val
    else:
        return None, None, None

    candidates = [address + val, val] if _is_riscv(arch) else [val]
    if pltmap is not None:
        for addr in candidates:
            name = pltmap.resolve_address(addr)
            if name:
                label = f"{name}@plt" if pltmap.in_plt(addr) else name
                return addr, name, label
    return candidates[0], None, None


def _is_riscv(arch: str) -> bool:
    return arch.lower().replace("-", "").startswith("riscv")


def call_sites_to_dicts(sites: Iterable[CallSite]) -> list[dict]:
    return [
        {
            "address": hex(s.address),
            "target_plt": s.target_plt,
            "target_func": s.target_func,
            "target_addr": hex(s.target_addr) if s.target_addr is not None else None,
            "is_dangerous": s.is_dangerous,
            "safe_alt": s.safe_alt,
            "cwe": s.cwe,
            "category": s.category,
            "prove_supported": s.prove_supported,
            "frame_size": s.frame_size,
            "stack_capacity": s.stack_capacity,
            "risk_level": s.risk_level,
            "capacity_source": s.capacity_source,
            "capacity_confident": s.capacity_confident,
            "capacity_reason": s.capacity_reason,
        }
        for s in sites
    ]
