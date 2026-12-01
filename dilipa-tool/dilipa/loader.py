"""最小共享对象装载器 —— 把 musl libc 这类 .so 装到 Unicorn 里并自行重定位.

为什么需要它:
  prove 原先靠「假导入桩 + 内置 C 语义」模拟库函数, 覆盖面受限于白名单.
  真实二进制的瓶颈不是 PIE 支持, 而是 libc 语义覆盖度 —— 那就把真 libc 装进来,
  让 strcpy / mempcpy / getutxent 这些跑真实代码.

为什么选 musl 而不是 glibc:
  glibc 的 libc.so 依赖 ld.so 提供的 _rtld_global 等内部符号, 单独装载会崩;
  musl 的 ldso 就是 libc.so 自身, 自包含. 实测 Alpine musl-1.2.5:
  4 个 PT_LOAD, 无 PT_TLS, 无 IRELATIVE, 仅 21 条重定位 (15 GLOB_DAT + 6 JUMP_SLOT).

范围(刻意不做):
  * 不跑 __libc_start_main / ld.so 启动流程 —— 只装载+重定位, 不初始化 libc 全局状态.
    纯内存/字符串函数不需要初始化; stdio/malloc 若依赖 libc 内部状态,
    行为可能与真机不同, 结论里会带 real_libc 标记供甄别.
  * IRELATIVE(ifunc) 不执行 resolver, 回退到调用方提供的假桩, 并计入统计.
  * 不实现线程/信号/系统调用代理.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from elftools.elf.elffile import ELFFile
from unicorn import Uc, UcError, UC_PROT_ALL

PAGE = 0x1000

_R_64 = 1
_R_GLOB_DAT = 6
_R_JUMP_SLOT = 7
_R_RELATIVE = 8
_R_IRELATIVE = 37


class LoaderError(RuntimeError):
    pass


def apply_relr(uc: Uc, elf, bias: int) -> int:
    """应用 SHT_RELR(.relr.dyn) 打包相对重定位, 返回处理槽数.

    Alpine / 新版 GNU ld 默认开 --pack-relative-relocs, 相对重定位不再进 .rela.dyn,
    而是紧凑编码进 .relr.dyn. 只处理 SHT_RELA 会漏掉**全部**相对重定位 ——
    表现就是全局指针仍是文件里的裸偏移, 一解引用就跳到 0x9xxxx 之类的地址.

    编码: 偶数项 = 一个地址(处理该项后游标=地址+8); 奇数项 = 位图,
    第 i 位对应游标 + i*8. 每个槽的加数就是它当前的值, 结果 = 原值 + bias.
    """
    section = None
    for sec in elf.iter_sections():
        if sec["sh_type"] == "SHT_RELR" or sec.name == ".relr.dyn":
            section = sec
            break
    if section is None:
        return 0

    data = section.data()

    def _bump(offset: int) -> bool:
        addr = bias + offset
        try:
            val = struct.unpack("<Q", uc.mem_read(addr, 8))[0]
            uc.mem_write(addr, struct.pack("<Q", (val + bias) & 0xFFFFFFFFFFFFFFFF))
            return True
        except UcError:
            return False

    count = 0
    cursor = 0
    for i in range(0, len(data) - 7, 8):
        entry = struct.unpack("<Q", data[i:i + 8])[0]
        if entry & 1 == 0:
            cursor = entry
            if _bump(cursor):
                count += 1
            cursor += 8
        else:
            bits = entry >> 1
            for j in range(63):
                if bits >> j & 1 and _bump(cursor + j * 8):
                    count += 1
            cursor += 63 * 8
    return count


@dataclass
class RelocStats:
    relative: int = 0
    symbol: int = 0
    unresolved: list = field(default_factory=list)
    ifunc_skipped: int = 0
    relr: int = 0

    def as_dict(self) -> dict:
        return {
            "relative": self.relative,
            "symbol": self.symbol,
            "unresolved": self.unresolved,
            "ifunc_skipped": self.ifunc_skipped,
            "relr": self.relr,
        }


class SharedObject:
    """一个按 bias 就位的 ET_DYN 共享对象."""
    def __init__(self, path: str | Path, bias: int):
        self.path = Path(path)
        self.blob = self.path.read_bytes()
        self.bias = bias
        self.elf = ELFFile(__import__("io").BytesIO(self.blob))
        if str(self.elf.header.e_type) != "ET_DYN":
            raise LoaderError(f"{self.path.name} 不是 ET_DYN, 不能作为共享对象装载")
        self.segments = [s for s in self.elf.iter_segments() if s["p_type"] == "PT_LOAD"]
        if not self.segments:
            raise LoaderError(f"{self.path.name} 没有 PT_LOAD 段")
        self.stats = RelocStats()

    @property
    def range(self) -> tuple[int, int]:
        lo = min(self.bias + int(s["p_vaddr"]) for s in self.segments) & ~(PAGE - 1)
        hi = max(self.bias + int(s["p_vaddr"]) + int(s["p_memsz"]) for s in self.segments)
        return lo, (hi + PAGE - 1) & ~(PAGE - 1)

    def contains(self, addr: int) -> bool:
        lo, hi = self.range
        return lo <= addr < hi

    # ── 映射 ────────────────────────────────────────────────────

    def map(self, uc: Uc) -> None:
        ranges = []
        for s in self.segments:
            lo = (self.bias + int(s["p_vaddr"])) & ~(PAGE - 1)
            hi = (self.bias + int(s["p_vaddr"]) + int(s["p_memsz"]) + PAGE - 1) & ~(PAGE - 1)
            ranges.append((lo, hi))
        merged: list[tuple[int, int]] = []
        for lo, hi in sorted(ranges):
            if merged and lo <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
            else:
                merged.append((lo, hi))
        for lo, hi in merged:
            uc.mem_map(lo, hi - lo, UC_PROT_ALL)
        for s in self.segments:
            off = int(s["p_offset"])
            filesz = min(int(s["p_filesz"]), max(0, len(self.blob) - off))
            if filesz > 0:
                uc.mem_write(self.bias + int(s["p_vaddr"]), self.blob[off:off + filesz])

    # ── 符号 ────────────────────────────────────────────────────

    def symbols(self) -> dict[str, int]:
        """已定义且全局可见的符号 → 绝对地址. 只认 .dynsym(动态链接语义)."""
        out: dict[str, int] = {}
        dyn = self.elf.get_section_by_name(".dynsym")
        if dyn is None:
            return out
        for sym in dyn.iter_symbols():  # type: ignore[attr-defined]
            if sym["st_shndx"] == "SHN_UNDEF" or not int(sym["st_value"]):
                continue
            if sym["st_info"]["bind"] not in ("STB_GLOBAL", "STB_WEAK"):
                continue
            name = sym.name
            if name and name not in out:
                out[name] = self.bias + int(sym["st_value"])
        return out

    # ── 重定位 ──────────────────────────────────────────────────

    def apply_relocations(self, uc: Uc,
                          lookup: Callable[[str], Optional[int]],
                          unresolved_stub: Callable[[str], int]) -> RelocStats:
        """lookup 找不到的符号交给 unresolved_stub(假导入桩), 不静默写 0."""
        for sec in self.elf.iter_sections():
            if sec["sh_type"] != "SHT_RELA":
                continue
            try:
                symtab = self.elf.get_section(sec["sh_link"])
            except Exception:
                continue
            for rel in sec.iter_relocations():  # type: ignore[attr-defined]
                r_info = int(rel["r_info"])
                rtype = r_info & 0xFFFFFFFF
                sym_idx = r_info >> 32
                offset = self.bias + int(rel["r_offset"])
                addend = int(rel["r_addend"])

                if rtype == _R_RELATIVE:
                    value = self.bias + addend
                    self.stats.relative += 1
                elif rtype == _R_IRELATIVE:
                    self.stats.ifunc_skipped += 1
                    continue
                elif rtype in (_R_64, _R_GLOB_DAT, _R_JUMP_SLOT):
                    if sym_idx == 0:
                        value = self.bias + addend
                    else:
                        sym = symtab.get_symbol(sym_idx)  # type: ignore[attr-defined]
                        if sym["st_shndx"] == "SHN_UNDEF" or not int(sym["st_value"]):
                            addr = lookup(sym.name)
                            if addr is None:
                                addr = unresolved_stub(sym.name)
                                self.stats.unresolved.append(sym.name)
                            value = addr
                        else:
                            value = self.bias + int(sym["st_value"])
                            value += addend if rtype == _R_64 else 0
                    self.stats.symbol += 1
                else:
                    continue

                try:
                    uc.mem_write(offset, struct.pack("<Q", value & 0xFFFFFFFFFFFFFFFF))
                except UcError:
                    continue
        self.stats.relr = apply_relr(uc, self.elf, self.bias)
        return self.stats
