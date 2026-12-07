"""dilipa audit — 只读的二进制加固体检.

回答两个问题:
  A. 基础加固: PIE / NX / RELRO / Stack Canary（只看 ELF 头与段，不反汇编）
  B. FORTIFY 覆盖: 危险函数调用里多少是「裸」的、多少已被 glibc FORTIFY 换成 *_chk

**只读**：本模块不写任何文件、不改二进制。与 --guard / --replace 的区别：
  --guard/--replace 会产出补丁文件; audit 只评估、输出报告。

关于 .plt.sec（CET/IBT）：现代 glibc 二进制的库函数调用常是 `call .plt.sec_thunk`,
条目形态 `endbr64; jmp [rip+got]`。**pltmap.py 现已在其两条构建路径里双登记 endbr64
偏移并支持在 entry 内搜索 `ff 25`**, 故 build_plt_map 能直接解析 .plt.sec——本模块
不再需要单独的就地解码（此前那段临时逻辑已移除, 避免两套并行逻辑分叉）。
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from elftools.elf.elffile import ELFFile

from .elf_parser import parse_elf
from .pltmap import build_plt_map
from .disassembler import disassemble
from .danger_funcs import DANGER_NAMES

# 裸函数 → FORTIFY 加固版本（放在 audit.py，不写进 danger_funcs.py，以免影响补丁逻辑）
FORTIFY_MAP: dict[str, str] = {
    "strcpy": "__strcpy_chk",
    "strcat": "__strcat_chk",
    "sprintf": "__sprintf_chk",
    "vsprintf": "__vsprintf_chk",
    "snprintf": "__snprintf_chk",
    "memcpy": "__memcpy_chk",
    "memmove": "__memmove_chk",
    "memset": "__memset_chk",
    "printf": "__printf_chk",
    "readlink": "__readlink_chk",
}

# 「危险拷贝」子集：结论里的「危险调用总数」只数这些（printf/memmove/memset 等不在内，
# 避免把 587 处 printf 也算成「危险」，与工具既有 DANGER_NAMES 口径一致）
_DANGEROUS_COPY = {f for f in FORTIFY_MAP if f in DANGER_NAMES}

_DF_BIND_NOW = 0x8   # DT_FLAGS 里的 DF_BIND_NOW 位
_DF_1_NOW    = 0x1   # DT_FLAGS_1 里的 DF_1_NOW 位 (-z now 的另一种标记, 部分工具链用这个)
_PF_X = 0x1          # PF_X：段可执行


def _read_text(path: str) -> bytes:
    with open(path, "rb") as f:
        sec = ELFFile(f).get_section_by_name(".text")
        if sec is None:
            return b""
        data = sec.data()
        return data or b""


def _hardening(path: str) -> dict:
    """从 ELF 头/段/动态段判断基础加固（不反汇编）.

    NX 三态 (对齐 checksec):
      True  → 有 GNU_STACK 且不可执行 (NX 开启)
      False → 有 GNU_STACK 且可执行 (NX 关闭)
      None  → 无 GNU_STACK (旧内核/某些链接器, 未知)

    RELRO full 判据三者任一 (对齐 checksec):
      DT_BIND_NOW tag 存在
      DT_FLAGS & DF_BIND_NOW
      DT_FLAGS_1 & DF_1_NOW
    """
    pie = False
    nx: Optional[bool] = None   # 三态
    nx_seen = False
    relro_seg = False
    bind_now = False
    with open(path, "rb") as f:
        elf = ELFFile(f)
        pie = str(elf.header.e_type) == "ET_DYN"
        for seg in elf.iter_segments():
            ptype = seg["p_type"]
            if ptype == "PT_GNU_STACK":
                nx_seen = True
                nx = not bool(seg["p_flags"] & _PF_X)
            elif ptype == "PT_GNU_RELRO":
                relro_seg = True
            elif ptype == "PT_DYNAMIC":
                for tag in seg.iter_tags():
                    d_tag = tag.entry.d_tag
                    if d_tag == "DT_BIND_NOW":
                        bind_now = True
                    elif d_tag == "DT_FLAGS":
                        if (getattr(tag.entry, "d_val", 0) or 0) & _DF_BIND_NOW:
                            bind_now = True
                    elif d_tag == "DT_FLAGS_1":
                        # DF_1_NOW = 0x1 (对齐 checksec)
                        if (getattr(tag.entry, "d_val", 0) or 0) & _DF_1_NOW:
                            bind_now = True
    if not nx_seen:
        nx = None   # 无 GNU_STACK → unknown

    if relro_seg:
        relro = "full" if bind_now else "partial"
    else:
        relro = "none"
    return {"pie": pie, "nx": nx, "relro": relro}


def audit(path: str | Path) -> dict:
    """执行加固体检，返回结构化报告（不写盘）。"""
    path = str(path)
    info = parse_elf(path)
    pm = build_plt_map(path)   # 已能解析 .plt.sec(含 endbr64 双登记) 与 -fno-plt GOT

    # 取所有已知符号名: PLT ∪ GOT ∪ 静态函数符号 ∪ .symtab/.dynsym 符号
    # （-fno-plt 二进制的库函数只在 GOT；.plt.sec 的 _chk 已在 build_plt_map 里登记）
    names: set[str] = set(pm.name_to_stub.keys())
    names |= {n for n in pm.got_to_name.values() if n}
    names |= {n for n in pm.sym_to_name.values() if n}
    names |= set(info.symbols.keys())

    h = _hardening(path)
    h["canary"] = "__stack_chk_fail" in names       # 栈保护失败函数存在 = 开了 canary
    fortify_enabled = any(n.endswith("_chk") for n in names)

    # 反汇编统计 call（-fno-plt 的 GOT 间接调用 + .plt.sec thunk 均已由 pltmap 解析）
    # 覆盖全部可执行段: .init/.fini/.text.unlikely 里的危险调用不能漏, 否则
    # 「FORTIFY 覆盖」统计会低估, 和 analyze 的口径也不一致.
    call_sites = []
    for seg in info.exec_sections:
        res = disassemble(seg.data, seg.vaddr, info.arch, info.bits,
                          pltmap=pm, endian=info.endian)
        call_sites.extend(res.call_sites)
    if not info.exec_sections:
        code = _read_text(path)      # 回退: 无 section 表的样本
        if code and info.text_vaddr is not None:
            res = disassemble(code, info.text_vaddr, info.arch, info.bits,
                              pltmap=pm, endian=info.endian)
            call_sites = res.call_sites

    functions: dict[str, dict] = {}
    dangerous_bare = 0     # 「危险拷贝」子集的裸调用总数（结论用）
    for bare, checked in FORTIFY_MAP.items():
        bare_calls = [c for c in call_sites if c.target_func == bare]
        checked_calls = [c for c in call_sites if c.target_func == checked]
        nb, nc = len(bare_calls), len(checked_calls)
        if bare in _DANGEROUS_COPY:
            dangerous_bare += nb
        if nb + nc == 0:
            continue        # 两者都为 0 的函数不出现在报告里
        coverage = (nc / (nb + nc)) if (nb + nc) else None
        functions[bare] = {
            "checked_name": checked,
            "bare": nb,
            "checked": nc,
            "coverage": coverage,
            "bare_addresses": [hex(c.address) for c in bare_calls[:5]],
        }

    if not functions:
        conclusion = "未发现危险函数调用"
    elif not fortify_enabled:
        conclusion = f"FORTIFY 未启用，{dangerous_bare} 处危险拷贝调用全部裸露"
    elif dangerous_bare > 0:
        conclusion = f"已启用 FORTIFY，但仍有 {dangerous_bare} 处危险拷贝调用裸露（覆盖不全），建议逐处复核"
    else:
        conclusion = "已启用 FORTIFY，危险拷贝调用全部走加固版本"

    return {
        "tool": "dilipa",
        "cmd": "audit",
        "path": path,
        "arch": info.arch,
        "bits": info.bits,
        "hardening": h,
        "fortify": {"enabled": fortify_enabled, "functions": functions},
        "conclusion": conclusion,
    }
