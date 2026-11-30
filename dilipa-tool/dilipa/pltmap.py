"""PLT / GOT 名称映射 — 把 call 的立即数目标解析回函数名.

背景: capstone 对真实 ELF 反汇编 `call strcpy@plt` 时只会输出 `call 0x1234`,
因为 ELF 里没有符号化文本. 必须借助 relocation + PLT stub 才能还原函数名.

为什么改用 pwntools:
  原先手写「解 .rela.plt → 扫 `ff 25` stub」两条路径, 在下列情形会漏:
    - 用 -fno-plt 编译: 根本没有 .plt, 调用走 `call qword ptr [rip+got]`
    - CET/IBT 下 .plt.sec / .plt.got 与 .plt 混排, 只按固定 entsize 扫会错位
    - ARM / MIPS 的 stub 是 `ldr/add pc` 形态, 不是 `ff 25`
    - 带符号版本 (strcpy@GLIBC_2.2.5) 时名字对不上
  pwnlib.elf.ELF 内部走 pyelftools + 重定位表, 上述差异都已处理, 并在真实
  二进制上验证多年. 本项目只做一层包装, 不再自维护解析细节.

算法出处 (移植/依赖关系):
  pwntools (Gallopsled / pwntools 团队) — MIT License
  上游: https://github.com/Gallopsled/pwntools   pwnlib/elf/elf.py
    - ELF.plt              → PltMap.name_to_stub / stub_to_name
    - ELF.got              → PltMap.name_to_got
    - ELF.functions        → PltMap.sym_to_name (仅 STT_FUNC)
    - ELF.get_section_by_name() → PltMap.plt_ranges

回退路径 (重要):
  若运行环境没有安装 pwntools, 自动退回内置的 pyelftools 解析
  (`_build_by_pyelftools`), 保证课程演示机零额外依赖也能跑.
  requirements.txt 里 pwntools 是可选项, 装了就优先用它.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


@dataclass
class PltMap:
    """一张从地址到函数名的双向索引.

    覆盖两种情形:
      - 动态链接: call → PLT stub (stub_to_name)
      - 静态链接: call → 函数符号地址 (sym_to_name, 来自 .symtab/.dynsym)

    另存 name_to_got: 用于 --detour 模式 —— 当目标函数没有现成 PLT stub
    (如 -fno-plt 编译) 时, 在已加载空隙注入 `jmp qword ptr [rip+got]`
    跳板, 需要知道该函数对应的 GOT 槽位地址.
    """

    name_to_stub: dict[str, int] = field(default_factory=dict)   # strcpy -> 0x401030
    stub_to_name: dict[int, str] = field(default_factory=dict)   # 0x401030 -> strcpy
    name_to_got: dict[str, int] = field(default_factory=dict)    # strcpy -> 0x404018
    got_to_name: dict[int, str] = field(default_factory=dict)    # 0x404018 -> strcpy
    plt_ranges: list[tuple[int, int]] = field(default_factory=list)  # [(start, end)]
    sym_to_name: dict[int, str] = field(default_factory=dict)    # 函数符号地址 -> 名字
    source: str = "unknown"                                      # pwntools / pyelftools

    def resolve_address(self, addr: int) -> Optional[str]:
        """call 目标地址 → 函数名, 不是已知函数则返回 None."""
        return self.stub_to_name.get(addr) or self.sym_to_name.get(addr)

    def in_plt(self, addr: int) -> bool:
        """地址是否落在任何 PLT 段内 (补丁目标合法性检查用)."""
        return any(start <= addr < end for start, end in self.plt_ranges)

    def available_names(self) -> list[str]:
        return sorted(self.name_to_stub)

    def lookup_target(self, name: str) -> Optional[int]:
        """函数名 → 可重定向到的地址: 优先 PLT stub, 静态链接时用函数符号地址."""
        if name in self.name_to_stub:
            return self.name_to_stub[name]
        for addr, sym_name in self.sym_to_name.items():
            if sym_name == name:
                return addr
        return None

    def lookup_got(self, name: str) -> Optional[int]:
        """函数名 → GOT 槽位地址 (--detour 造跳板用)."""
        return self.name_to_got.get(name)


def build_plt_map(path: str | Path) -> PltMap:
    """解析 ELF 的 PLT / GOT / relocation, 返回地址↔名字映射.

    优先走 pwntools; 未安装或解析失败时退回 pyelftools 实现.
    """
    path = Path(path)

    try:
        pm = _build_by_pwntools(path)
        if pm.name_to_stub or pm.sym_to_name or pm.name_to_got:
            return pm
    except ImportError:
        pass  # 没装 pwntools —— 正常回退
    except Exception:
        pass  # 畸形 ELF / pwnlib 内部异常 —— 回退, 不让上层崩

    return _build_by_pyelftools(path)


# ── 主路径: pwntools ──────────────────────────────────────────


def _read_alloc_bytes(path: Path, addr: int, n: int) -> bytes:
    """按虚拟地址从已加载段/节读取 n 字节（用于判断 endbr64 前缀）。

    优先 PT_LOAD 段，其次 SHF_ALLOC 节；读不到返回空字节。不用 pwntools 的 elf.read，
    因为无程序头的 fixture 上 elf.read 会失败，而按节偏移一律可读。
    """
    try:
        from elftools.elf.elffile import ELFFile
        from elftools.elf.constants import SH_FLAGS
        with path.open("rb") as f:
            elf = ELFFile(f)
            for seg in elf.iter_segments():
                if seg["p_type"] == "PT_LOAD":
                    va, sz, off = int(seg["p_vaddr"]), int(seg["p_filesz"]), int(seg["p_offset"])
                    if va <= addr < va + sz:
                        f.seek(off + (addr - va))
                        return f.read(n)
            for sec in elf.iter_sections():
                if sec["sh_flags"] & SH_FLAGS.SHF_ALLOC:
                    va, sz, off = int(sec["sh_addr"]), int(sec["sh_size"]), int(sec["sh_offset"])
                    if va <= addr < va + sz:
                        f.seek(off + (addr - va))
                        return f.read(n)
    except Exception:
        pass
    return b""


def _build_by_pwntools(path: Path) -> PltMap:
    """用 pwnlib.elf.ELF 一次性拿到 plt / got / functions."""
    from pwnlib.elf.elf import ELF  # 延迟导入: 没装时抛 ImportError 由上层接住

    pm = PltMap(source="pwntools")
    elf = ELF(str(path), checksec=False)

    # 1) PLT stub ↔ 函数名
    for name, addr in (elf.plt or {}).items():
        addr = int(addr)
        pm.name_to_stub[name] = addr
        pm.stub_to_name.setdefault(addr, name)
        # CET: 现代 glibc 的 .plt.sec 条目是 `endbr64; jmp [rip+got]`; pwntools 记录的是
        # jmp 地址(entry+4), 而 call 实际跳到 entry 起点(entry, 先跑 endbr64)。
        # 若 jmp 前 4 字节确为 endbr64(f3 0f 1e fa), 把 entry 起点也登记成同名函数。
        if addr >= 4:
            pre = _read_alloc_bytes(path, addr - 4, 4)
            if pre == b"\xf3\x0f\x1e\xfa":
                pm.stub_to_name.setdefault(addr - 4, name)

    # 2) GOT 槽位 ↔ 函数名 (detour 造跳板时用)
    for name, addr in (elf.got or {}).items():
        addr = int(addr)
        pm.name_to_got[name] = addr
        pm.got_to_name.setdefault(addr, name)

    # 3) 函数符号 (静态链接 / 非 PLT 调用兜底)
    try:
        for name, func in (elf.functions or {}).items():
            addr = int(func.address)
            if addr:
                pm.sym_to_name.setdefault(addr, name)
    except Exception:
        pass

    # 4) PLT 段范围 (用于 in_plt 合法性检查)
    for sec_name in (".plt", ".plt.sec", ".plt.got"):
        try:
            sec = elf.get_section_by_name(sec_name)
        except Exception:
            sec = None
        if sec is None:
            continue
        try:
            start = int(sec.header.sh_addr)
            size = int(sec.header.sh_size)
        except Exception:
            continue
        if size > 0 and (start, start + size) not in pm.plt_ranges:
            pm.plt_ranges.append((start, start + size))

    return pm


# ── 回退路径: pyelftools (原实现, 零额外依赖) ─────────────────


def _build_by_pyelftools(path: Path) -> PltMap:
    """内置解析: .rela.plt + `ff 25` stub 扫描 + 符号表兜底.

    只支持 x86/x86-64 的 PLT 形态; 其他架构靠符号表兜底.
    """
    from elftools.elf.elffile import ELFFile

    pm = PltMap(source="pyelftools")

    with path.open("rb") as f:
        elf = ELFFile(f)

        # 1) relocation → GOT 地址 ↔ 函数名
        got_to_name: dict[int, str] = {}
        for sec in elf.iter_sections():
            if sec["sh_type"] not in ("SHT_RELA", "SHT_REL"):
                continue
            if not sec.name.startswith((".rela.plt", ".rel.plt")):
                continue
            symtab = elf.get_section(int(sec["sh_link"]))
            if symtab is None:
                continue
            for rel in sec.iter_relocations():
                sym_idx = int(rel["r_info_sym"])
                if sym_idx == 0:
                    continue
                try:
                    sym = symtab.get_symbol(sym_idx)
                except Exception:
                    continue
                name = sym.name
                if name:
                    got_addr = int(rel["r_offset"])
                    got_to_name[got_addr] = name
                    pm.name_to_got[name] = got_addr
                    pm.got_to_name.setdefault(got_addr, name)

        # 1b) -fno-plt 风格的 .rela.dyn / .rel.dyn: R_X86_64_GLOB_DAT(6) → GOT 槽↔函数名
        #     Alpine/musl 的 coreutils 没有 .plt, 库函数全走 `call qword ptr [rip+disp]`
        #     直接读 GOT; 这些 GOT 槽来自 .rela.dyn 的 GLOB_DAT 重定位, 必须在此登记,
        #     否则没装 pwntools 的机器在 -fno-plt 二进制上会完全失效.
        for sec in elf.iter_sections():
            if sec["sh_type"] not in ("SHT_RELA", "SHT_REL"):
                continue
            if not sec.name.startswith((".rela.dyn", ".rel.dyn")):
                continue
            try:
                symtab = elf.get_section(int(sec["sh_link"]))
            except (KeyError, TypeError, ValueError):
                symtab = None
            if symtab is None:
                continue
            for rel in sec.iter_relocations():
                try:
                    rtype = int(rel["r_info_type"])
                    sym_idx = int(rel["r_info_sym"])
                except (KeyError, TypeError, ValueError):
                    continue
                if rtype != 6 or sym_idx == 0:      # R_X86_64_GLOB_DAT
                    continue
                try:
                    sym = symtab.get_symbol(sym_idx)
                except Exception:
                    continue
                name = sym.name
                if not name:
                    continue
                got_addr = int(rel["r_offset"])
                got_to_name[got_addr] = name
                pm.name_to_got.setdefault(name, got_addr)
                pm.got_to_name.setdefault(got_addr, name)

        # 2) PLT stub → 它读取的 GOT 槽位 → 函数名
        for sec_name in (".plt.sec", ".plt", ".plt.got"):
            sec = elf.get_section_by_name(sec_name)
            if sec is None or sec["sh_type"] != "SHT_PROGBITS":
                continue
            start = int(sec["sh_addr"])
            size = int(sec["sh_size"])
            entsize = int(sec["sh_entsize"]) or 16
            data = sec.data() or b""
            if size <= 0 or len(data) < size:
                continue
            pm.plt_ranges.append((start, start + size))

            # ELF64 x86-64 stub: `ff 25 disp32`(jmp qword ptr [rip+disp32]), 但 CET 的
            # .plt.sec 前面还有 endbr64: `f3 0f 1e fa; [f2] ff 25 disp32`. 故在**每个 entry
            # 内搜索** ff 25, 而不是只看 entry 起点; 命中后:
            #   jmp 起点 = entry_start + hit; RIP 基准 = jmp 起点 + 6; got = 基准 + disp.
            for base in range(0, size - 5, entsize):
                entry_start = start + base
                window = data[base: base + entsize]
                hit = -1
                for k in range(0, len(window) - 5):
                    if window[k] == 0xFF and window[k + 1] == 0x25:
                        hit = k
                        break
                if hit < 0:
                    continue
                disp = struct.unpack_from("<i", window, hit + 2)[0]
                got_addr = entry_start + hit + 6 + disp
                name = got_to_name.get(got_addr)
                if not name:
                    continue        # .plt[0] 的 resolver 槽(ff 35/ff 25 指向 .got.plt+16)无重定位名, 自然跳过
                jmp_addr = entry_start + hit
                pm.stub_to_name[jmp_addr] = name
                pm.name_to_stub.setdefault(name, jmp_addr)
                # CET: jmp 前 4 字节是 endbr64 → entry 起点(call 实际落点)也登记
                if hit >= 4 and window[hit - 4: hit] == b"\xf3\x0f\x1e\xfa":
                    pm.stub_to_name.setdefault(entry_start, name)

        # 3) 静态链接兜底: .symtab/.dynsym 里的函数符号 (st_value != 0)
        #    ESP32 ROM / 静态链接程序没有 PLT, call 直接指向函数地址
        for sec_name in (".symtab", ".dynsym"):
            sec = elf.get_section_by_name(sec_name)
            if sec is None or sec["sh_type"] not in ("SHT_SYMTAB", "SHT_DYNSYM"):
                continue
            for sym in sec.iter_symbols():  # type: ignore[attr-defined]
                if sym["st_info"]["type"] != "STT_FUNC":
                    continue
                value = int(sym["st_value"])
                if value and sym.name:
                    pm.sym_to_name.setdefault(value, sym.name)

    return pm
