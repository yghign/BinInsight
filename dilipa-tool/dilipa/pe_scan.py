"""PE 扫描原型 —— 识别对导入函数 (IAT) 的调用, 复用 ELF 侧的危险函数判定.

PE 与 ELF 的调用形态差异:
  ELF (x86-64):  call rel32 → .plt stub → jmp [GOT]
  PE  (x86-64):  call qword ptr [rip + disp]  → 直接读 IAT 槽

所以这里不需要 PLT 映射, 只要把 `call [mem]` 的目标地址算出来, 查 IAT 槽
地址表即可得到函数名.

范围: 只认直接 `call [IAT]` / `jmp [IAT]`; 寄存器间接调用 (call rax) 静态不可解,
跳过. 不做栈容量估算 (PE 原型只做「调了哪些危险导入」).
"""
from __future__ import annotations

import ctypes
from functools import lru_cache

from capstone import Cs, CS_ARCH_X86, CS_MODE_32, CS_MODE_64
from capstone.x86 import X86_OP_MEM, X86_REG_RIP, X86_REG_EIP

from . import __version__
from .danger_funcs import (
    DANGER_NAMES, safe_replace, cwe_of, category_of, is_prove_supported,
)
from .pe_parser import PeInfo, PeSection, parse_pe

# dbghelp UnDecorateSymbolName 的标志:
#   NO_ACCESS_SPECIFIERS(0x80) | NO_MEMBER_TYPE(0x200)
#   | NO_MS_KEYWORDS(0x2) | NO_FUNCTION_RETURNS(0x4)
# 目标是把 "public: __cdecl QString::QString(char const * __ptr64) __ptr64"
# 精简成 "QString::QString(char const *)".
_UNDNAME_FLAGS = 0x0080 | 0x0200 | 0x0002 | 0x0004


@lru_cache(maxsize=4096)
def demangle_msvc(name: str) -> str:
    """MSVC C++ 修饰名 → 可读签名.

    例: ??0QString@@QEAA@PEBD@Z → QString::QString(char const *)
    非修饰名 (CreateFileW 等) 或非 Windows 环境原样返回.
    """
    if not name.startswith("?"):
        return name
    try:
        from ctypes import wintypes
        fn = ctypes.WinDLL("dbghelp.dll").UnDecorateSymbolName
        fn.argtypes = [wintypes.LPCSTR, wintypes.LPSTR, wintypes.DWORD, wintypes.DWORD]
        fn.restype = wintypes.DWORD
        buf = ctypes.create_string_buffer(2048)
        rc = fn(name.encode("ascii", "replace"), buf, 2048, _UNDNAME_FLAGS)
        if rc:
            return buf.value.decode("utf-8", "replace")
    except Exception:  # noqa: BLE001 — 非 Windows / 缺 dbghelp 时保持原名
        pass
    return name


def _mem_call_target(insn, bits: int) -> int | None:
    """把 `call [mem]` 的目标内存地址算出来; 寄存器间接/非内存操作数返回 None."""
    for op in insn.operands:
        if op.type != X86_OP_MEM:
            continue
        m = op.mem
        if m.base == X86_REG_RIP or (bits == 32 and m.base == X86_REG_EIP):
            return insn.address + insn.size + m.disp
        if m.base == 0 and m.index == 0:          # 绝对地址寻址
            return m.disp & ((1 << bits) - 1)
    return None


def _make_call(func: str, addr: int, target: int, sec: PeSection, info: PeInfo) -> dict:
    dangerous = func in DANGER_NAMES
    base_va = info.image_base + sec.virtual_address
    return {
        "address": hex(addr),
        "target_func": func,
        "target_func_display": demangle_msvc(func),   # C++ 修饰名的可读形式
        "target_addr": hex(target),
        "is_dangerous": dangerous,
        "safe_alt": safe_replace(func) if dangerous else None,
        "cwe": cwe_of(func) if dangerous else None,
        "category": category_of(func) if dangerous else None,
        "prove_supported": is_prove_supported(func) if dangerous else False,
        "frame_size": None,
        "stack_capacity": None,
        "risk_level": "none",              # PE 原型不算栈风险
        "capacity_source": None,
        "capacity_confident": False,
        "capacity_reason": None,
        "section": sec.name,
        "file_offset": sec.raw_offset + (addr - base_va),
    }


def scan_pe(path: str, with_instructions: bool = False) -> dict:
    """扫描 PE 的可执行段, 返回与 ELF analyze 对齐的报告结构.

    with_instructions=True 时在 report["_instructions"] 放指令流 (带 section),
    供 GUI 渲染; 不写入 JSON 报告.
    """
    info = parse_pe(path)

    if info.bits not in (32, 64):
        raise ValueError(f"不支持的 PE 位数: {info.bits}")

    md = Cs(CS_ARCH_X86, CS_MODE_64 if info.bits == 64 else CS_MODE_32)
    md.detail = True
    # .text 里嵌有跳转表/对齐填充, 线性扫描遇到无效字节会整体停止;
    # skipdata 让 capstone 按 1 字节跳过继续, 保证段内后面的 call 不被漏掉.
    md.skipdata = True

    calls: list[dict] = []
    instruction_count = 0
    scanned_sections: list[str] = []
    instructions: list[dict] = []

    for sec in info.exec_sections:
        scanned_sections.append(sec.name)
        base_va = info.image_base + sec.virtual_address
        for insn in md.disasm(sec.data, base_va):
            if insn.mnemonic == ".byte":      # skipdata 跳过数据字节, 不计入指令
                continue
            instruction_count += 1
            if with_instructions:
                instructions.append({
                    "addr": hex(insn.address),
                    "mnemonic": insn.mnemonic,
                    "op_str": insn.op_str,
                    "section": sec.name,
                })
            if insn.mnemonic not in ("call", "jmp"):
                continue
            target = _mem_call_target(insn, info.bits)
            if target is None:
                continue
            func = info.iat.get(target)
            if func is None:
                continue
            calls.append(_make_call(func, insn.address, target, sec, info))

    dangerous = [c for c in calls if c["is_dangerous"]]
    dlls = sorted({imp.dll for imp in info.imports})

    report = {
        "tool": "dilipa",
        "version": __version__,
        "cmd": "scan-pe",
        "path": str(info.path),
        "arch": info.arch,
        "bits": info.bits,
        "endian": "little",
        "e_type": "pe",
        "dotnet": info.is_dotnet,
        "entry": hex(info.entry),
        "image_base": hex(info.image_base),
        "sections": [s.name for s in info.sections],
        "scanned_sections": scanned_sections,
        "import_dlls": dlls,
        "import_count": len(info.imports),
        "iat_slots": len(info.iat),
        "calls": calls,
        "dangerous": dangerous,
        "stack_risks": [],
        "instruction_count": instruction_count,
    }
    if with_instructions:
        report["_instructions"] = instructions
    return report
