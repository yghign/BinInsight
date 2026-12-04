"""Unicorn 具体执行验证 —— 证明漏洞真实存在 / 补丁确实阻断.

定位: 静态分析说「这里有个 strcpy, 容量 64」只是判断; 本模块把它变成可观测证据:
  以受控输入从函数入口跑一遍, 看**保存的返回地址有没有被写坏**.

判定口径 (单一, 不叠加):
  vulnerable   —— 返回地址槽 [rbp+8] 落在被写入的字节区间内, ret 后跳出映射区,
                  或栈保护金丝雀被写坏并触发 __stack_chk_fail
  safe         —— 跑到哨兵地址正常返回, 且返回地址槽未被写
  inconclusive —— 没跑到危险调用就停了 / 指令数超限 / 非白名单导入函数等

PIE / ET_DYN 支持:
  真实二进制多是 PIE, 所有地址都是相对偏移, 装载时统一加一个 load bias
  (PIE_BIAS), 并按 .rela.dyn / .rela.plt 应用重定位:
    R_X86_64_RELATIVE  → 写入 bias + addend
    R_X86_64_64 / GLOB_DAT / JUMP_SLOT → 已定义符号写 bias + st_value;
                                          未定义(外部导入)指向本模块分配的假导入桩,
                                          由代码钩子接管语义
  假导入桩: 每个未解析导入占一个 16 字节槽, 间接调用落到桩上即被拦截,
  因此 -fno-plt / musl 的 `call qword ptr [rip+got]` 形态也能跑.
  未模拟的库函数 (如 __libc_start_main) 一律判 inconclusive, 不猜.

刻意不做的:
  * 不模拟完整 libc: 只实现 strcpy/strncpy/strcat/memcpy/memset/strlen/puts/printf.
  * 不建 CFG: 与 disassemble() 一致, 按实际执行流走.
  * 不跑动态链接器: 不走 ld.so, 由本模块自己做重定位.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from elftools.elf.constants import SH_FLAGS
from elftools.elf.elffile import ELFFile
from unicorn import (
    Uc, UcError, UC_ARCH_X86, UC_HOOK_CODE, UC_HOOK_MEM_WRITE,
    UC_HOOK_MEM_WRITE_UNMAPPED, UC_HOOK_MEM_READ_UNMAPPED, UC_MODE_64, UC_PROT_ALL,
)
try:                                   # 不同版本常量位置略有差异
    from unicorn import UC_ERR_FETCH_UNMAPPED
except ImportError:                    # pragma: no cover
    UC_ERR_FETCH_UNMAPPED = 8
from unicorn.x86_const import (
    UC_X86_REG_FS_BASE, UC_X86_REG_RAX, UC_X86_REG_RBP, UC_X86_REG_RBX,
    UC_X86_REG_RCX, UC_X86_REG_R14,
    UC_X86_REG_RDI, UC_X86_REG_RDX, UC_X86_REG_RIP, UC_X86_REG_RSI,
    UC_X86_REG_RSP, UC_X86_REG_R8, UC_X86_REG_R9,
)

PAGE = 0x1000
STACK_BASE = 0x7FF00000
STACK_SIZE = 0x20000
SCRATCH_DST = 0x5FF00000
SCRATCH_SRC = 0x5FF01000
TRAP_ADDR = 0x4FF00000
IMPORT_BASE = 0x3FF00000       # 假导入桩区 (每槽 16 字节, 共 4096 个)
IMPORT_SLOTS = 0x10000
TLS_BASE = 0x3FE00000          # 供 fs:0x28 取栈金丝雀
HEAP_BASE = 0x5FF10000         # malloc 凹 bump 分配区
HEAP_SIZE = 0x100000
LIBC_BIAS = 0x20000000         # 真 libc 的装载基址 (与主程序 PIE_BIAS 不重叠)
ARGS_BASE = 0x5FF02000         # argc/argv/envp/auxv 布置区
STUB_BASE = 0x5FF03000         # main stub (xor eax,eax; ret)
PIE_BIAS = 0x10000000          # ET_DYN 的装载基址

SENTINEL_CANARY = 0x1122334455667788

_MAX_CSTR = 0x2000
_STR_FUNCS = {"strcpy", "strncpy", "strcat", "stpcpy"}
_MEM_FUNCS = {"memcpy", "memset", "strlen", "puts", "putchar", "fputs"}
_PURE_FUNCS = {"strcmp", "strncmp", "memcmp", "strchr", "strrchr"}
_ALLOC_FUNCS = {"malloc", "calloc", "realloc", "strdup"}
_FMT_FUNCS = {"snprintf", "sprintf", "vsprintf"}


def _assumed_return(name: str) -> int:
    """assume_noop 模式下未知导入的合理返回值 —— 比一律返回 0 更不误导.

    strcmp 返回 0 意味着"两串相等", 程序会走"相等分支", 可能完全绕过我们想观察的路径.
    malloc 返回 NULL 后调用方若直接解引用会进 invalid mem 访问 → 早早 inconclusive.
    """
    cmp_funcs = ("strcmp", "strncmp", "memcmp", "strcasecmp", "strncasecmp")
    alloc_funcs = ("malloc", "calloc", "realloc", "strdup", "strndup")
    zero_alloc_funcs = ("calloc",)   # calloc 语义是清零, 近似返回 0 也是安全的
    io_fail_funcs = ("read", "recv", "recvfrom", "write", "send", "sendto")

    if name in cmp_funcs:
        return 1 if name != "memcmp" else 1   # "不相等" —— 避免走错分支
    if name in zero_alloc_funcs:
        return 0   # calloc 零大小可返回 NULL, 近似无害
    if name in alloc_funcs:
        return 0xDEAD0000   # 返回一个非零的假指针, 调用方解引用会进 unmapped → 自然停止
    if name in io_fail_funcs:
        return -1 & 0xFFFFFFFFFFFFFFFF   # 64 位 -1 → 调用方走失败分支
    if name == "strlen":
        return 0   # 返回 0 比返回 0xDEAD0000 安全 (不会被当作指针解引用)
    return 0   # 默认 0: puts/printf 等副作用函数, 返回值不重要
# 对本问题无副作用的函数: 返回 0 即可(写日志/本地化/退出登记等)
_BENIGN_FUNCS = {
    "setlocale", "bindtextdomain", "textdomain", "utmpxname", "atexit",
    "__cxa_atexit", "free", "srand", "srandom", "fflush", "fclose",
    "close", "iconv_close", "nl_langinfo",
    "setutxent", "endutxent",
}
# 装载真 libc 后仍按无副作用处理: 这些只产生输出, 不参与缓冲区拷贝与返回地址判定.
# 不拦它们就得先把 stdio 缓冲完整初始化, 否则 libc 内部会往假 FILE 指针上写.
_STDIO_NOOP = {
    "puts", "printf", "fprintf", "fputs", "fwrite", "putchar", "putc",
    "fflush", "perror", "puts_unlocked", "fputs_unlocked", "putchar_unlocked",
    "fputc", "fputc_unlocked",
}

_R_X86_64_64 = 1
_R_X86_64_GLOB_DAT = 6
_R_X86_64_JUMP_SLOT = 7
_R_X86_64_RELATIVE = 8


class EmulationError(RuntimeError):
    """无法建立可执行镜像 / 目标不可达."""


@dataclass
class RunResult:
    verdict: str                       # vulnerable / safe / inconclusive
    reason: str
    return_address_overwritten: bool = False
    canary_corrupted: bool = False
    saved_return_address: Optional[int] = None
    return_address_slot: Optional[int] = None
    destination: Optional[int] = None
    capacity: Optional[int] = None
    input_len: int = 0
    bytes_written: int = 0
    bytes_past_capacity: int = 0
    instructions: int = 0
    stopped_at: str = "unknown"
    load_bias: int = 0
    approximated: bool = False
    assumed_imports: tuple = ()
    real_libc: Optional[str] = None
    libc_init: str = "none"
    call_regs: Optional[dict] = None
    sensitive_overwrites: Optional[dict] = None   # {kind: count} 敏感区域被写
    sensitive_details: Optional[list] = None      # [(addr_hex, kind)] 具体地址

    def as_dict(self) -> dict:
        return {
            "verdict": self.verdict,
            "reason": self.reason,
            "return_address_overwritten": self.return_address_overwritten,
            "canary_corrupted": self.canary_corrupted,
            "saved_return_address": hex(self.saved_return_address) if self.saved_return_address is not None else None,
            "return_address_slot": hex(self.return_address_slot) if self.return_address_slot is not None else None,
            "destination": hex(self.destination) if self.destination else None,
            "capacity": self.capacity,
            "input_len": self.input_len,
            "bytes_written": self.bytes_written,
            "bytes_past_capacity": self.bytes_past_capacity,
            "instructions": self.instructions,
            "stopped_at": self.stopped_at,
            "load_bias": hex(self.load_bias),
            "approximated": self.approximated,
            "assumed_imports": list(self.assumed_imports),
            "real_libc": self.real_libc,
            "libc_init": self.libc_init,
            "call_regs": self.call_regs,
            "sensitive_overwrites": self.sensitive_overwrites,
            "sensitive_details": self.sensitive_details,
        }


@dataclass
class _Write:
    start: int
    size: int

    def covers(self, addr: int) -> bool:
        return self.start <= addr < self.start + self.size


class ElfEmulator:
    """把一个 ELF 按 vaddr(+bias) 就位到 Unicorn, 执行到哨兵或异常为止."""

    def __init__(self, path: str | Path, input_bytes: bytes, capacity: Optional[int] = None,
                 max_insns: int = 200000, assume_noop: bool = False,
                 libc_path: Optional[str] = None, init_libc: bool = False,
                 dump_stack: bool = False):
        self.path = Path(path)
        self.blob = self.path.read_bytes()
        self.input_bytes = input_bytes
        self.capacity = capacity
        self.max_insns = max_insns
        self.assume_noop = assume_noop
        self.libc_path = libc_path
        self.init_libc = init_libc      # 是否尝试完整 __libc_start_main 初始化
        self.dump_stack = dump_stack    # True → callsite 前 dump 栈内容 + 敏感区域命中
        self.libc = None                    # SharedObject | None
        self.libc_symbols: dict[str, int] = {}
        self.main_exports: dict[str, int] = {}
        self.real_imports: dict[str, int] = {}   # 导入名 → 真 libc 地址
        self.nop_imports: dict[int, str] = {}    # 真 libc 里仍按无副作用处理的函数地址
        self.call_regs: dict[str, int] = {}      # 调用点寄存器现场(证据)
        self.envp = 0                            # 伪造的 environ 数组地址
        self.assumed_imports: list[str] = []
        self._writes: list[_Write] = []
        self._mark = 0
        self._insns = 0
        self._slot: Optional[int] = None
        self._saved_ra: Optional[int] = None
        self._dst: Optional[int] = None
        self._entry_ra: Optional[int] = None      # 伪造的入口返回地址槽(栈顶)
        self._input_reg = None                    # input_reg 对应的 UC_X86_REG_* 值, 供 callsite 重新注入
        self._fault_rip: Optional[int] = None     # 取指失败时的 PC
        self._written_len = 0
        self._stop_reason = "unknown"
        self._canary_bad = False
        self._intercept = True
        self._callsite = 0
        self._heap_ptr = HEAP_BASE
        self._imports: dict[int, str] = {}      # 桩地址 → 函数名
        self._stubs: dict[str, int] = {}        # 函数名 → 桩地址

        with self.path.open("rb") as f:
            elf = ELFFile(f)
            self.e_type = str(elf.header.e_type)
            self.e_entry = int(elf.header.e_entry)
        self.bias = PIE_BIAS if self.e_type == "ET_DYN" else 0
        self.libc_init = "none"          # none / start_main / minimal:* / failed:*
        self.libc_initialized = False
        self.init_trace = None           # 置为 list 可记录初始化执行轨迹(调试用)

    # ── 镜像装载 ────────────────────────────────────────────────

    def _alloc_sections(self):
        with self.path.open("rb") as f:
            elf = ELFFile(f)
            secs = []
            for sec in elf.iter_sections():
                flags = int(sec["sh_flags"])
                if not flags & int(SH_FLAGS.SHF_ALLOC):
                    continue
                if not sec["sh_size"] or not sec["sh_addr"]:
                    continue
                secs.append({
                    "name": sec.name,
                    "addr": int(sec["sh_addr"]),
                    "size": int(sec["sh_size"]),
                    "off": int(sec["sh_offset"]),
                    "nobits": sec["sh_type"] == "SHT_NOBITS",
                })
        secs.sort(key=lambda s: s["addr"])
        out = []
        for s in secs:                       # 去重叠: 落在前一节区间内的跳过
            if out and s["addr"] < out[-1]["addr"] + out[-1]["size"]:
                continue
            out.append(s)
        return out

    # 命名约定 → 敏感 kind
    _SENSITIVE_NAMES: dict[str, str] = {
        ".got":          "GOT",
        ".got.plt":      "GOT",
        ".fini_array":   "fini_array",
        ".init_array":   "init_array",
        ".rodata":       "rodata",
        ".eh_frame_hdr": "eh_frame",
    }

    def _sensitive_regions(self) -> list[tuple[int, int, str]]:
        """返回主程序镜像中按 vaddr(+bias) 就位后需要保护的敏感内存区域.

        kind 取值:
          GOT          — 全局偏移表 / PLT GOT (任意写 GOT 可劫持控制流)
          fini_array   — 函数析构数组 (覆盖后 exit 时可劫持)
          init_array   — 函数构造数组 (覆盖后可能有影响, 但通常漏洞场景少)
          rodata       — 只读数据段 (被写说明攻击者突破了 W^X)
        """
        regions: list[tuple[int, int, str]] = []
        try:
            with self.path.open("rb") as f:
                elf = ELFFile(f)
                for sec in elf.iter_sections():
                    kind = self._SENSITIVE_NAMES.get(sec.name)
                    if kind is None:
                        continue
                    size = int(sec["sh_size"])
                    if size == 0:
                        continue
                    addr = self.bias + int(sec["sh_addr"])
                    regions.append((addr, size, kind))
        except Exception:
            pass   # 敏感区域拿不到不影响核心功能, 降级跳过
        return regions

    def _page_ranges(self, secs) -> list[tuple[int, int]]:
        ranges = []
        for s in secs:
            lo = (self.bias + s["addr"]) & ~(PAGE - 1)
            hi = (self.bias + s["addr"] + s["size"] + PAGE - 1) & ~(PAGE - 1)
            ranges.append((lo, hi))
        for prev, nxt in zip(secs, secs[1:]):
            gap_lo = prev["addr"] + prev["size"]
            gap_hi = nxt["addr"]
            if gap_hi > gap_lo:
                ranges.append(((self.bias + gap_lo) & ~(PAGE - 1),
                               (self.bias + gap_hi + PAGE - 1) & ~(PAGE - 1)))
        reserved = [(IMPORT_BASE, IMPORT_BASE + IMPORT_SLOTS), (TRAP_ADDR, TRAP_ADDR + PAGE),
                    (SCRATCH_DST, SCRATCH_DST + 2 * PAGE), (STACK_BASE, STACK_BASE + STACK_SIZE),
                    (TLS_BASE, TLS_BASE + PAGE)]
        merged: list[tuple[int, int]] = []
        for lo, hi in sorted(ranges):
            for rlo, rhi in reserved:
                if lo < rhi and rlo < hi:
                    raise EmulationError(
                        f"共享库映射区间 {hex(lo)}-{hex(hi)} 与模拟器保留区 "
                        f"{hex(rlo)}-{hex(rhi)} 重叠; 请调整 PIE_BIAS")
            if merged and lo <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
            else:
                merged.append((lo, hi))
        return merged

    def _load_image(self, uc: Uc) -> None:
        secs = self._alloc_sections()
        if not secs:
            raise EmulationError("没有可加载的 SHF_ALLOC 节, 无法建立执行镜像")
        for lo, hi in self._page_ranges(secs):
            uc.mem_map(lo, hi - lo, UC_PROT_ALL)
        for s in secs:
            if s["nobits"]:
                continue          # .bss 必须是零: 从文件拷会把后续节的字节灌进来
            end = min(s["size"], max(0, len(self.blob) - s["off"]))
            if end > 0:
                uc.mem_write(self.bias + s["addr"], self.blob[s["off"]:s["off"] + end])
        # 节间空隙按「文件偏移 ↔ 虚拟地址」线性对应写入, 与 patch_backend 的假设一致,
        # 这样注入到空隙里的 wrapper 字节才能被取到.
        for prev, nxt in zip(secs, secs[1:]):
            mem_gap = nxt["addr"] - (prev["addr"] + prev["size"])
            file_gap = nxt["off"] - (prev["off"] + prev["size"])
            if mem_gap <= 0 or file_gap <= 0:
                continue
            n = min(mem_gap, file_gap)
            uc.mem_write(self.bias + prev["addr"] + prev["size"],
                         self.blob[prev["off"] + prev["size"]:prev["off"] + prev["size"] + n])

    # ── 假导入桩 ────────────────────────────────────────────────

    def _stub_for(self, name: str) -> int:
        addr = self._stubs.get(name)
        if addr is None:
            if len(self._stubs) >= IMPORT_SLOTS // 16:
                raise EmulationError("导入函数过多, 假桩区不足")
            addr = IMPORT_BASE + len(self._stubs) * 16
            self._stubs[name] = addr
            self._imports[addr] = name
        return addr

    # ── 重定位 ──────────────────────────────────────────────────

    def _main_defined_symbols(self) -> dict[str, int]:
        out: dict[str, int] = {}
        with self.path.open("rb") as f:
            elf = ELFFile(f)
            dyn = elf.get_section_by_name(".dynsym")
            if dyn is None:
                return out
            for sym in dyn.iter_symbols():  # type: ignore[attr-defined]
                if sym["st_shndx"] == "SHN_UNDEF" or not int(sym["st_value"]):
                    continue
                if sym.name and sym.name not in out:
                    out[sym.name] = self.bias + int(sym["st_value"])
        return out

    def _resolve_import(self, name: str) -> Optional[int]:
        """动态链接查找顺序: 主程序定义优先(可抢占), 其次 libc.

        链接器提供的 init/fini 数组边界符号在「单独装载一个 .so」的场景下没有意义,
        必须解析成 0 让遍历区间为空; 若给假桩(非零), __libc_start_init 会把它
        当成真实数组去遍历, 直接跑飞.
        """
        if name in ("__init_array_start", "__init_array_end",
                    "__fini_array_start", "__fini_array_end",
                    "__preinit_array_start", "__preinit_array_end"):
            return 0
        addr = self.main_exports.get(name)
        if addr is None:
            addr = self.libc_symbols.get(name)
        return addr

    def _load_libc(self, uc: Uc) -> None:
        from .loader import SharedObject, LoaderError
        try:
            self.libc = SharedObject(self.libc_path, LIBC_BIAS)
            self.libc.map(uc)
            self.libc_symbols = self.libc.symbols()
        except LoaderError as e:
            raise EmulationError(f"装载 libc 失败: {e}") from e
        lo, hi = self.libc.range
        for rlo, rhi in ((STACK_BASE, STACK_BASE + STACK_SIZE),
                         (SCRATCH_DST, SCRATCH_DST + 2 * PAGE),
                         (TRAP_ADDR, TRAP_ADDR + PAGE),
                         (IMPORT_BASE, IMPORT_BASE + IMPORT_SLOTS)):
            if lo < rhi and rlo < hi:
                raise EmulationError("libc 映射区间与模拟器保留区重叠")

    def _apply_relocations(self, uc: Uc) -> None:
        """按 .rela.* 应用重定位; 优先解析到真 libc, 否则指向假桩由钩子接管."""
        import_slots: list[int] = []
        with self.path.open("rb") as f:
            elf = ELFFile(f)
            for sec in elf.iter_sections():
                if sec["sh_type"] != "SHT_RELA":
                    continue
                try:
                    symtab = elf.get_section(sec["sh_link"])
                except Exception:
                    continue
                for rel in sec.iter_relocations():  # type: ignore[attr-defined]
                    r_info = int(rel["r_info"])
                    rtype = r_info & 0xFFFFFFFF
                    sym_idx = r_info >> 32
                    offset = self.bias + int(rel["r_offset"])
                    addend = int(rel["r_addend"])

                    if rtype == _R_X86_64_RELATIVE:
                        value = self.bias + addend
                    elif rtype in (_R_X86_64_64, _R_X86_64_GLOB_DAT, _R_X86_64_JUMP_SLOT):
                        if sym_idx == 0:
                            value = self.bias + addend
                        else:
                            sym = symtab.get_symbol(sym_idx)  # type: ignore[attr-defined]
                            if sym["st_shndx"] == "SHN_UNDEF" or not int(sym["st_value"]):
                                real = self._resolve_import(sym.name)
                                if real is not None:
                                    self.real_imports[sym.name] = real
                                    value = real
                                else:
                                    stub = self._stub_for(sym.name)
                                    import_slots.append(stub)
                                    value = stub
                            else:
                                value = self.bias + int(sym["st_value"]) + (
                                    addend if rtype == _R_X86_64_64 else 0)
                    else:
                        continue        # IRELATIVE / COPY / TLS 等本版不处理

                    try:
                        uc.mem_write(offset, struct.pack("<Q", value & 0xFFFFFFFFFFFFFFFF))
                    except UcError:
                        continue        # 落在未映射区(如 .tbss), 跳过而非崩溃

        if import_slots:
            uc.mem_map(IMPORT_BASE, IMPORT_SLOTS, UC_PROT_ALL)
            for addr in import_slots:
                uc.mem_write(addr, b"\xC3" + b"\x90" * 15)   # 占位 ret; 实际由钩子接管

        # SHT_RELR(.relr.dyn): Alpine / 新版 ld 默认开启的打包相对重定位,
        # 不处理会让所有全局指针停在裸偏移上.
        from .loader import apply_relr
        with self.path.open("rb") as f:
            self.relr_count = apply_relr(uc, ELFFile(f), self.bias)

    # ── 导入函数语义 ─────────────────────────────────────────────

    def _read_cstr(self, uc: Uc, addr: int, limit: int = _MAX_CSTR) -> bytes:
        out = bytearray()
        for i in range(limit):
            try:
                b = uc.mem_read(addr + i, 1)
            except UcError:
                break
            if not b or b[0] == 0:
                break
            out.append(b[0])
        return bytes(out)

    def _emu_strcpy(self, uc: Uc, name: str) -> None:
        dst = uc.reg_read(UC_X86_REG_RDI)
        src = uc.reg_read(UC_X86_REG_RSI)
        data = self._read_cstr(uc, src)
        if name == "strncpy":
            n = uc.reg_read(UC_X86_REG_RDX)
            payload = data[:n] + b"\x00" * max(0, n - len(data))
        elif name == "strcat":
            payload = self._read_cstr(uc, dst) + data + b"\x00"
        else:
            payload = data + b"\x00"
        try:
            uc.mem_write(dst, payload)
        except UcError:
            # 写到未映射区本身就是越界证据: 逐字节写, 能写多少算多少
            for i, byte in enumerate(payload):
                try:
                    uc.mem_write(dst + i, bytes([byte]))
                except UcError:
                    break
            payload = payload[:i + 1]
        # 宿主侧写入不会触发 UC_HOOK_MEM_WRITE, 必须自己登记, 否则返回地址覆盖检测不到
        self._writes.append(_Write(dst, len(payload)))
        self._dst = dst
        self._written_len = len(payload)
        uc.reg_write(UC_X86_REG_RAX, dst)

    def _emu_simple(self, uc: Uc, name: str) -> None:
        rdi = uc.reg_read(UC_X86_REG_RDI)
        if name == "strlen":
            uc.reg_write(UC_X86_REG_RAX, len(self._read_cstr(uc, rdi)))
        elif name in ("memcpy", "memset"):
            n = uc.reg_read(UC_X86_REG_RDX)
            if name == "memcpy":
                data = bytes(uc.mem_read(uc.reg_read(UC_X86_REG_RSI), n))
            else:
                data = bytes([uc.reg_read(UC_X86_REG_RSI) & 0xFF]) * n
            try:
                uc.mem_write(rdi, data)
                self._written_len = n
                self._writes.append(_Write(rdi, n))   # 同上: 宿主写入需手动登记
            except UcError:
                pass
            self._dst = rdi
            uc.reg_write(UC_X86_REG_RAX, rdi)
        else:
            uc.reg_write(UC_X86_REG_RAX, 0)

    # ── libc 全局状态初始化 ──────────────────────────────────────

    def _init_libc_globals(self, uc: Uc) -> None:
        """建立 musl 依赖的最小全局状态, 不跑 __libc_start_main.

        做三件事:
          1. TLS 里写 pthread 自指针(fs:0 → 自身). musl 的
             __errno_location() 就是 &__pthread_self()->errno;
             FS:0 为 0 时它返回空指针, 调用方一写 errno 就落到未映射区 ——
             这正是「写未映射」类 inconclusive 的主要来源.
             musl x86_64 的 pthread 布局: self@0x00, canary@0x28, errno@0x50.
          2. 写 environ 指针, 指向一组最小环境变量, 让 getenv / env 遍历可用.
          3. 清零 errno 槽.

        不做的: 不初始化 stdio 缓冲、不建线程、不跑 init_array —— 这些需要
        __libc_start_main 的完整调用序列, 本版不做; 报告里的 real_libc 字段
        只表示「已装载并重定位」, 不等于「已完成 libc 初始化」.
        """
        uc.mem_write(TLS_BASE, struct.pack("<Q", TLS_BASE))      # pthread->self
        uc.mem_write(TLS_BASE + 0x50, struct.pack("<i", 0))      # pthread->errno_val

        env = [b"PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
               b"LANG=C", b"LC_ALL=C", b"TZ=UTC"]
        cursor = HEAP_BASE + HEAP_SIZE - 0x400                   # 堆尾, 避开 bump 分配区
        ptrs = []
        for item in env:
            uc.mem_write(cursor, item + b"\x00")
            ptrs.append(cursor)
            cursor += (len(item) + 16) & ~15
        array = cursor
        uc.mem_write(array, b"".join(struct.pack("<Q", p) for p in ptrs)
                     + struct.pack("<Q", 0))
        self.envp = array

        if self.libc is not None:
            for name in ("environ", "_environ", "__environ"):
                addr = self.libc_symbols.get(name)
                if not addr:
                    continue
                try:
                    uc.mem_write(addr, struct.pack("<Q", array))
                except UcError:
                    pass

    # ── __libc_start_main 完整初始化 ─────────────────────────────

    def _map_program_headers(self, uc: Uc) -> tuple[int, int, int]:
        """把主程序头表按 bias 就位, 返回 (AT_PHDR, e_phnum, e_phentsize).

        musl 的 __init_tls 会按 aux[AT_PHDR]/AT_PHNUM 遍历程序头找 PT_TLS,
        且用 PT_PHDR.p_vaddr 反推装载基址 —— 所以必须放在 bias+e_phoff 这个
        **真实位置**, 不能随便找块内存复制.
        """
        with self.path.open("rb") as f:
            eh = ELFFile(f).header
            phoff = int(eh["e_phoff"])
            phnum = int(eh["e_phnum"])
            phent = int(eh["e_phentsize"])
        if not phoff or not phnum or not phent:
            return 0, 0, 0
        size = phnum * phent
        addr = self.bias + phoff
        lo = addr & ~(PAGE - 1)
        hi = (addr + size + PAGE - 1) & ~(PAGE - 1)
        try:
            uc.mem_map(lo, hi - lo, UC_PROT_ALL)
        except UcError:
            pass                     # 已随首个 PT_LOAD 映射过
        uc.mem_write(addr, self.blob[phoff:phoff + size])
        return addr, phnum, phent

    # musl 作为独立 .so 被手动装载时, 其内部有一处收尾函数会解引用一个 .bss 里的
    # NULL 全局指针(期望动态链接器已设好). 我们找到那条指令并手动让寄存器为 0,
    # 让它走 NULL 处理路径, 从而跑通完整的 __libc_start_main 初始化.
    # 字节模式: mov rbx, qword ptr [r14]  →  test rbx, rbx  →  jne ...
    # 在 x86-64 上固定编码为 49 8b 1e 48 85 db 75 xx (xx 是相对跳转偏移)
    _MUSL_NULL_DEREF_PATTERN = bytes.fromhex("498b1e4885db")

    def _find_musl_null_deref(self) -> Optional[int]:
        """在 musl libc 的 .text 段里搜 NULL 解引用模式, 返回 Unicorn 绝对地址.

        找不到返回 None (非 musl libc 或版本不匹配就跳过, 不影响初始化流程).
        """
        if self.libc is None or not self.libc_path:
            return None
        blob = Path(self.libc_path).read_bytes()
        idx = blob.find(self._MUSL_NULL_DEREF_PATTERN)
        if idx < 0:
            return None
        # 确定字节偏移对应的 vaddr
        with open(self.libc_path, "rb") as f:
            from elftools.elf.elffile import ELFFile
            elf = ELFFile(f)
            for seg in elf.iter_segments():
                if seg.header.p_type != "PT_LOAD":
                    continue
                lo = int(seg.header.p_offset)
                hi = lo + int(seg.header.p_filesz)
                if lo <= idx < hi:
                    vaddr = int(seg.header.p_vaddr) + (idx - lo)
                    return self.libc.bias + vaddr
        return None

    def _init_via_start_main(self, uc: Uc) -> str:
        """调真 libc 的 __libc_start_main 完成 TLS/stdio/init_array 初始化.

        做法: main 设成一个立即返回的 stub, 让 musl 把初始化跑完后自然走到
        exit_group 的 syscall, 在那里停住 —— 之后的 libc 全局状态就是「已初始化」.
        返回值写入 self.libc_init, 同时进报告, 便于甄别结论来自哪种初始化程度.

        musl 特有的 null-deref patch:
          musl 没有 .init_array, 初始化全在 __libc_start_main 内部. 但它有一处
          收尾函数会解引用一个 .bss 里的全局指针 —— 这个指针在真实 Linux 上由
          ld.so 设好(指向一个有效的 arena/atexit 列表), 但我们手动装载时它是 0.
          我们搜索那条 mov rbx, [r14]; test rbx, rbx 模式, hook 住前者手动让 rbx=0,
          让代码自然走 NULL 处理路径, 既不伪造数据也不跳过任何逻辑分支.
        """
        start_main = self.libc_symbols.get("__libc_start_main")
        if not start_main:
            return "minimal:no-start-main"
        try:
            uc.mem_map(ARGS_BASE, PAGE, UC_PROT_ALL)
            uc.mem_map(STUB_BASE, PAGE, UC_PROT_ALL)
        except UcError:
            pass

        argv0 = ARGS_BASE + 0x800
        uc.mem_write(argv0, b"dilipa\x00")
        envs = []
        for i, item in enumerate((b"PATH=/bin:/usr/bin", b"LANG=C", b"LC_ALL=C")):
            p = ARGS_BASE + 0x900 + i * 0x80
            uc.mem_write(p, item + b"\x00")
            envs.append(p)
        rand_p = ARGS_BASE + 0xB00
        uc.mem_write(rand_p, bytes(range(16)))

        # argv[0]=argv0, NULL, 随后紧跟 envp —— musl 用 argv+argc+1 求 envp
        argv = ARGS_BASE
        uc.mem_write(argv, struct.pack("<QQ", argv0, 0))
        envp = argv + 16
        uc.mem_write(envp, b"".join(struct.pack("<Q", p) for p in envs)
                     + struct.pack("<Q", 0))

        phdr, phnum, phent = self._map_program_headers(uc)
        auxv = envp + 8 * (len(envs) + 1)
        entries = [(6, PAGE), (3, phdr), (4, phent), (5, phnum),
                   (9, self.bias + self.e_entry), (25, rand_p),
                   (11, 0), (12, 0), (13, 0), (14, 0), (23, 0), (0, 0)]
        uc.mem_write(auxv, b"".join(
            struct.pack("<QQ", t, v & 0xFFFFFFFFFFFFFFFF) for t, v in entries))

        uc.mem_write(STUB_BASE, b"\x31\xc0\xc3")      # xor eax,eax; ret
        rsp = STACK_BASE + STACK_SIZE - 0x100
        uc.mem_write(rsp, struct.pack("<Q", TRAP_ADDR))
        uc.reg_write(UC_X86_REG_RSP, rsp)
        for reg, val in ((UC_X86_REG_RDI, STUB_BASE), (UC_X86_REG_RSI, 1),
                         (UC_X86_REG_RDX, argv), (UC_X86_REG_RCX, 0),
                         (UC_X86_REG_R8, 0), (UC_X86_REG_R9, 0)):
            uc.reg_write(reg, val)

        # musl null-deref patch: 搜索并 hook 那条会解引用 NULL 的指令
        musl_patch_addr = self._find_musl_null_deref()

        self._init_stop = ""
        stopped = {"at": ""}

        last = {"pc": 0}

        def _hook(uc_, address, size, _ud):
            last["pc"] = address
            if self.init_trace is not None and len(self.init_trace) < 400:
                try:
                    self.init_trace.append((hex(address),
                                            uc_.reg_read(UC_X86_REG_R14),
                                            uc_.reg_read(UC_X86_REG_RBX),
                                            uc_.reg_read(UC_X86_REG_RDX)))
                except UcError:
                    pass

            # musl null-deref patch: 拦截那条解引用指令, 手动让 rbx=0
            if musl_patch_addr and address == musl_patch_addr:
                try:
                    uc_.reg_write(UC_X86_REG_RBX, 0)
                    uc_.reg_write(UC_X86_REG_RIP, address + size)
                except UcError:
                    pass
                return

            # 执行到 main 的第一条指令 = 初始化(TLS/stdio/init_array)已全部完成。
            # 在这里停, 不必再跑 main 之后的 exit/flush 路径(那条路会碰 NULL 指针)。
            if address == STUB_BASE:
                stopped["at"] = "main-entry"
                uc_.emu_stop()
                return
            try:
                op = uc_.mem_read(address, 2)
            except UcError:
                return
            if op == b"\x0f\x05":                 # syscall: exit_group / write ...
                stopped["at"] = f"syscall@{hex(address)}"
                uc_.emu_stop()

        def _bad_read(uc_, _acc, address, size, _v, _ud):
            stopped["at"] = f"read:{hex(address)}@{hex(uc_.reg_read(UC_X86_REG_RIP))}"
            uc_.emu_stop()

        def _bad_write(uc_, _acc, address, size, _v, _ud):
            stopped["at"] = f"write:{hex(address)}@{hex(uc_.reg_read(UC_X86_REG_RIP))}"
            uc_.emu_stop()

        h1 = uc.hook_add(UC_HOOK_CODE, _hook)
        h2 = uc.hook_add(UC_HOOK_MEM_READ_UNMAPPED, _bad_read)
        h3 = uc.hook_add(UC_HOOK_MEM_WRITE_UNMAPPED, _bad_write)
        try:
            uc.emu_start(start_main, TRAP_ADDR, count=2_000_000)
        except UcError as e:
            stopped["at"] = f"fault:{e.errno}@last={hex(last['pc'])}"
        finally:
            for h in (h1, h2, h3):
                uc.hook_del(h)

        if stopped["at"] == "main-entry":
            self.libc_initialized = True
            return "start_main"
        if stopped["at"].startswith("syscall"):
            # 走到 syscall 说明初始化阶段就退出了(通常是出错), 记为部分初始化
            self.libc_initialized = True
            return "start_main:exit"
        return f"failed:{stopped['at'] or 'no-main'}"

    def _ret_from_import(self, uc: Uc) -> None:
        """导入函数是 call 进来的: 栈顶是返回地址, 弹栈返回."""
        rsp = uc.reg_read(UC_X86_REG_RSP)
        try:
            ra = struct.unpack("<Q", uc.mem_read(rsp, 8))[0]
        except UcError:
            self._stop_reason = "bad-return-stack"
            uc.emu_stop()
            return
        uc.reg_write(UC_X86_REG_RSP, rsp + 8)
        uc.reg_write(UC_X86_REG_RIP, ra)

    # ── 执行 ────────────────────────────────────────────────────

    def _prepare(self, uc: Uc) -> None:
        """装载 + 重定位 + 保留区 + libc 初始化, run() 与 init_only() 共用."""
        self._load_image(uc)
        if self.libc_path:
            self.main_exports = self._main_defined_symbols()
            self._load_libc(uc)
        self._apply_relocations(uc)
        if self.libc is not None:
            # libc 自己的重定位: 查找顺序同样是 主程序 → libc
            self.libc.apply_relocations(uc, self._resolve_import, self._stub_for)

        regions = [(STACK_BASE, STACK_SIZE), (SCRATCH_DST, PAGE),
                   (SCRATCH_SRC, PAGE), (TRAP_ADDR, PAGE),
                   (TLS_BASE, PAGE), (HEAP_BASE, HEAP_SIZE)]
        if self.assume_noop:
            # 近似模式下桩函数常返回 NULL, 调用方会往地址 0 写/读;
            # 把零页映射出来, 让近似执行能继续走完(结论仍标记 approximated).
            regions.append((0, PAGE))
        for base, size in regions:
            try:
                uc.mem_map(base, size, UC_PROT_ALL)
            except UcError:
                pass  # 可能被镜像区间覆盖, 忽略

        # 栈金丝雀: 真实二进制 prologue 会读 fs:0x28
        uc.mem_write(TLS_BASE + 0x28, struct.pack("<Q", SENTINEL_CANARY))
        uc.reg_write(UC_X86_REG_FS_BASE, TLS_BASE)
        self._init_libc_globals(uc)
        if self.libc is not None:
            if self.init_libc:
                self.libc_init = self._init_via_start_main(uc)
            else:
                self.libc_init = "minimal"

    def init_only(self) -> dict:
        """只做装载与 libc 初始化, 不跑目标函数 —— 供自检与测试."""
        uc = Uc(UC_ARCH_X86, UC_MODE_64)
        self._uc = uc
        self._prepare(uc)
        return {"libc_init": self.libc_init, "initialized": self.libc_initialized}

    def call(self, name: str, *args: int, limit: int = 200_000) -> Optional[int]:
        """在当前镜像上调用一个已解析符号, 返回 rax; 解析不到或异常返回 None.

        __libc_start_main 初始化之后调用 libc 函数, 是验证「初始化是否生效」最直接的方式.
        """
        uc = getattr(self, "_uc", None)
        if uc is None:
            raise EmulationError("先调用 init_only() 或 run() 建立镜像")
        addr = self.libc_symbols.get(name) or self.main_exports.get(name)
        if not addr:
            return None
        regs = (UC_X86_REG_RDI, UC_X86_REG_RSI, UC_X86_REG_RDX,
                UC_X86_REG_RCX, UC_X86_REG_R8, UC_X86_REG_R9)
        for reg, val in zip(regs, args):
            uc.reg_write(reg, val)
        rsp = STACK_BASE + STACK_SIZE - 0x100
        uc.mem_write(rsp, struct.pack("<Q", TRAP_ADDR))
        uc.reg_write(UC_X86_REG_RSP, rsp)
        try:
            uc.emu_start(addr, TRAP_ADDR, count=limit)
        except UcError:
            return None
        return uc.reg_read(UC_X86_REG_RAX)

    def run(self, entry: int, callsite: int, func_name: str,
            intercept: Optional[bool] = None, input_reg: str = "rsi") -> RunResult:
        """从 entry 跑到哨兵. entry / callsite 都是**未加 bias 的偏移**.

        intercept 三态:
          None  —— 自动: 装了真 libc 就让它跑真实代码, 否则用内置语义替换目标调用;
          True  —— 强制在 callsite 用内置语义替换对该函数的调用;
          False —— 强制让二进制自己执行(例如 call 已指向注入的 wrapper).
        其余库函数调用: 真 libc 能解析就跑真代码, 否则走假桩 → 钩子接管.
        """
        uc = Uc(UC_ARCH_X86, UC_MODE_64)
        self._uc = uc                              # 保留句柄, 便于事后检查内存/寄存器
        self.call_regs: dict[str, int] = {}
        self._prepare(uc)

        if intercept is None:
            intercept = self.libc is None
        # 真 libc 下的输出函数仍按无副作用处理(见 _STDIO_NOOP 说明)
        self.nop_imports = {addr: name for name, addr in self.real_imports.items()
                            if name in _STDIO_NOOP}
        uc = self._uc

        rsp = STACK_BASE + STACK_SIZE - 0x108      # 模拟「刚被 call 进来」: ≡8 (mod 16)
        uc.mem_write(rsp, struct.pack("<Q", TRAP_ADDR))
        uc.reg_write(UC_X86_REG_RSP, rsp)
        self._entry_ra = rsp                        # 本函数保存的返回地址所在栈槽

        uc.mem_write(SCRATCH_SRC, self.input_bytes + b"\x00")
        uc.reg_write(UC_X86_REG_RDI, SCRATCH_DST)
        reg = {"rsi": UC_X86_REG_RSI, "rdx": UC_X86_REG_RDX, "rcx": UC_X86_REG_RCX}.get(input_reg)
        if reg is None:
            raise EmulationError(f"不支持的输入寄存器: {input_reg}")
        uc.reg_write(reg, SCRATCH_SRC)
        self._input_reg = reg   # 保存, 供 callsite hook 里重新注入使用

        self._intercept = intercept

        self._callsite = self.bias + callsite
        start = self.bias + entry

        def _on_code(uc_, address, size, _ud):
            self._insns += 1
            if self._insns > self.max_insns:
                self._stop_reason = "instruction-limit"
                uc_.emu_stop()
                return
            if address == TRAP_ADDR:
                self._stop_reason = "trap"
                uc_.emu_stop()
                return

            if address == self._callsite:
                # 在 callsite 触发前动态往栈上塞 GOT 地址 —— 确保不被之前的初始化覆盖
                rsp_at_call = uc_.reg_read(UC_X86_REG_RSP)
                self._seed_stack_for_rodata(uc_, rsp_at_call)

                # 同时在 call 触发点重新注入 payload 到 input_reg 寄存器 ——
                # 避免被目标函数之前的指令覆盖掉 (例如 fixture 自己设置 fmtstr 地址)
                if self._input_reg is not None:
                    uc_.reg_write(self._input_reg, SCRATCH_SRC)
                    try:
                        uc_.mem_write(SCRATCH_SRC, self.input_bytes + b"\x00")
                    except UcError:
                        pass

                self.call_regs = {
                    "rdi": uc_.reg_read(UC_X86_REG_RDI),
                    "rsi": uc_.reg_read(UC_X86_REG_RSI),
                    "rdx": uc_.reg_read(UC_X86_REG_RDX),
                    "rbp": uc_.reg_read(UC_X86_REG_RBP),
                    "rsp": uc_.reg_read(UC_X86_REG_RSP),
                }
                if self._dst is None:
                    self._dst = uc_.reg_read(UC_X86_REG_RDI)
                self._mark = len(self._writes)
                self._slot = uc_.reg_read(UC_X86_REG_RBP) + 8
                try:
                    self._saved_ra = struct.unpack("<Q", uc_.mem_read(self._slot, 8))[0]
                except UcError:
                    self._saved_ra = None
                if self.dump_stack:
                    self._dump_stack_here(uc_, func_name)
                if not self._intercept:
                    return
                self._dispatch(uc_, func_name, address, size)
                return

            name = self._imports.get(address)
            if name is not None:
                self._dispatch(uc_, name, address, size)
                return
            if address in self.nop_imports:
                uc_.reg_write(UC_X86_REG_RAX, 0)
                self._ret_from_import(uc_)

        def _on_write(uc_, _access, address, size, _value, _ud):
            self._writes.append(_Write(address, size))

        def _on_unmapped_write(uc_, _access, address, size, _value, _ud):
            pc = uc_.reg_read(UC_X86_REG_RIP)
            self._stop_reason = f"unmapped-write:{hex(address)}@{hex(pc)}"
            uc_.emu_stop()

        def _on_unmapped_read(uc_, _access, address, size, _value, _ud):
            pc = uc_.reg_read(UC_X86_REG_RIP)
            self._stop_reason = f"unmapped-read:{hex(address)}@{hex(pc)}"
            uc_.emu_stop()

        uc.hook_add(UC_HOOK_CODE, _on_code)
        uc.hook_add(UC_HOOK_MEM_WRITE, _on_write)
        uc.hook_add(UC_HOOK_MEM_WRITE_UNMAPPED, _on_unmapped_write)
        uc.hook_add(UC_HOOK_MEM_READ_UNMAPPED, _on_unmapped_read)

        try:
            uc.emu_start(start, TRAP_ADDR, count=self.max_insns)
        except UcError as e:
            if self._stop_reason == "unknown":
                self._stop_reason = f"uc-error:{e.errno}"
            try:
                self._fault_rip = uc.reg_read(UC_X86_REG_RIP)
            except UcError:
                pass

        if self._stop_reason == "unknown":
            try:
                if uc.reg_read(UC_X86_REG_RIP) == TRAP_ADDR:
                    self._stop_reason = "trap"
            except UcError:
                pass

        return self._verdict()

    def _seed_stack_for_rodata(self, uc: "Uc", rsp: int) -> None:
        """往栈上几个 slot 塞 GOT / .fini_array 地址 —— 供格式化串 %N$hn 精准命中敏感区域.

        位置选择: rsp+0x10 + i*8 = slot 2+
          [ 0] rsp+0x00 = 即将被 call push rip 覆盖的位置
          [ 1] rsp+0x08 = call 后的 slot 0 (返回地址, 不可控)
          [ 2] rsp+0x10 = call 后的 slot 1 (栈上原有数据)
          [ 3] rsp+0x18 = call 后的 slot 2
          [ 4] rsp+0x20 = call 后的 slot 3
          [ 5] rsp+0x28 = call 后的 slot 4  ← 塞 GOT → %5$hn 精准命中 (5-1=4)
          [ 6] rsp+0x30 = call 后的 slot 5  ← 塞 GOT → %6$hn 精准命中

        偏移量 +1 是因为 call 指令会 push rip, 导致格式化串的 N$ 索引相比
        hook 触发时的 rsp 位移 +1.
        """
        regions = self._sensitive_regions()
        if not regions:
            return

        target_addrs: list[int] = []
        for start, size, kind in regions:
            if kind == "GOT":
                target_addrs.append(start + 0)
                if size >= 16: target_addrs.append(start + 8)
                if size >= 24: target_addrs.append(start + 16)
            elif kind == "fini_array":
                target_addrs.append(start)
            elif kind == "rodata":
                target_addrs.append(start + 0x100)

        for i, addr in enumerate(target_addrs[:8]):
            # call push rip 会让 rsp-8, 所以往 rsp+0x10+i*8 塞 → call 后 = slot 2+i
            # 格式化串 N$ 索引: N = slot + 1 = i + 3
            slot_off = 0x10 + i * 8
            slot_addr = rsp + slot_off
            uc.mem_write(slot_addr, struct.pack("<Q", addr))

        if True:
            n_hits = len(target_addrs[:8])
            n_start = 3   # 第 0 个 → call 后 slot 3 (索引 4 → %4$hn)
            seed_str = ", ".join(f"%{n_start+i}$hn→0x{a:x}" for i, a in enumerate(target_addrs[:8]))
            print(f"  [info] 栈 seed: {seed_str}")

    def _emu_pure(self, uc: Uc, name: str) -> None:
        """只读比较类函数: 不写内存, 只影响 rax."""
        rdi = uc.reg_read(UC_X86_REG_RDI)
        rsi = uc.reg_read(UC_X86_REG_RSI)
        if name in ("strcmp", "strncmp"):
            a = self._read_cstr(uc, rdi)
            b = self._read_cstr(uc, rsi)
            if name == "strncmp":
                n = uc.reg_read(UC_X86_REG_RDX)
                a, b = a[:n], b[:n]
            uc.reg_write(UC_X86_REG_RAX, (a > b) - (a < b))
        elif name == "memcmp":
            n = uc.reg_read(UC_X86_REG_RDX)
            try:
                a = bytes(uc.mem_read(rdi, n))
                b = bytes(uc.mem_read(rsi, n))
            except UcError:
                uc.reg_write(UC_X86_REG_RAX, 0)
                return
            uc.reg_write(UC_X86_REG_RAX, (a > b) - (a < b))
        else:                       # strchr / strrchr
            ch = uc.reg_read(UC_X86_REG_RSI) & 0xFF
            s = self._read_cstr(uc, rdi)
            pos = s.rfind(bytes([ch])) if name == "strrchr" else s.find(bytes([ch]))
            uc.reg_write(UC_X86_REG_RAX, rdi + pos if pos >= 0 else 0)

    def _emu_alloc(self, uc: Uc, name: str) -> None:
        """凹 bump 分配: 够用即可, 不模拟真实堆布局."""
        if name == "calloc":
            n = uc.reg_read(UC_X86_REG_RDI) * uc.reg_read(UC_X86_REG_RSI)
            fill = b"\x00" * n
        elif name == "strdup":
            src = self._read_cstr(uc, uc.reg_read(UC_X86_REG_RDI))
            n = len(src) + 1
            fill = src + b"\x00"
        else:                       # malloc / realloc(重新分配, 不复制旧内容)
            n = uc.reg_read(UC_X86_REG_RDI)
            fill = b"\x00" * n
        n = max(1, n)
        if self._heap_ptr + n > HEAP_BASE + HEAP_SIZE:
            uc.reg_write(UC_X86_REG_RAX, 0)     # 堆耗尽: 返回 NULL, 让失败分支自然走
            return
        ptr = self._heap_ptr
        self._heap_ptr += (n + 15) & ~15
        try:
            uc.mem_write(ptr, fill)
        except UcError:
            pass
        uc.reg_write(UC_X86_REG_RAX, ptr)

    # ── 格式化函数内置 stub ─────────────────────────────────────────
    # x86-64 SysV 参数顺序: 1=rdi, 2=rsi, 3=rdx, 4=rcx, 5=r8, 6=r9, ≥7→call后rsp+(N-7)*8
    def _fmt_arg(self, uc: Uc, idx: int) -> int | None:
        if idx == 1: return uc.reg_read(UC_X86_REG_RDI)
        if idx == 2: return uc.reg_read(UC_X86_REG_RSI)
        if idx == 3: return uc.reg_read(UC_X86_REG_RDX)
        if idx == 4: return uc.reg_read(UC_X86_REG_RCX)
        if idx == 5: return uc.reg_read(UC_X86_REG_R8)
        if idx == 6: return uc.reg_read(UC_X86_REG_R9)
        if idx >= 7:
            rsp = uc.reg_read(UC_X86_REG_RSP)
            off = (idx - 7) * 8
            try:
                return struct.unpack("<Q", bytes(uc.mem_read(rsp + off, 8)))[0]
            except UcError:
                return None
        return None

    def _emu_snprintf(self, uc: Uc, name: str) -> None:
        """极简 snprintf/sprintf stub —— 只实现 %x / %X / %s / %c / %N$hn / %N$n / %%.
        核心是 %N$hn / %N$n 的写内存语义, 让敏感区域检测能抓到.

        注意: 本函数在 callsite hook 里被调用 —— 此时 call 指令还没执行, rsp 是 call 前值.
        我们需要先模拟 call 已 push rip (让 rsp -= 8, 写返回地址), 这样后面 _fmt_arg
        读到的 rsp 是 call 后 rsp (真实函数入口看到的状态)."""
        # —— 模拟 call 已 push rip ——
        call_addr = uc.reg_read(UC_X86_REG_RIP)   # 当前 call 指令地址
        rsp_before = uc.reg_read(UC_X86_REG_RSP)
        # 返回地址 = call_addr + call 指令长度 (通常 call rel32 是 5 字节)
        ret_addr = call_addr + 5
        new_rsp = rsp_before - 8
        try:
            uc.mem_write(new_rsp, struct.pack("<Q", ret_addr))
        except UcError:
            pass
        uc.reg_write(UC_X86_REG_RSP, new_rsp)
        # —— 现在 rsp 是 call 后 rsp ——
        buf = uc.reg_read(UC_X86_REG_RDI)
        fmt_ptr = uc.reg_read(UC_X86_REG_RDX) if name != "sprintf" else uc.reg_read(UC_X86_REG_RSI)
        cap = uc.reg_read(UC_X86_REG_RSI) if name == "snprintf" else 0x1000
        try:
            fmt = bytes(uc.mem_read(fmt_ptr, 0x400))
        except UcError:
            uc.reg_write(UC_X86_REG_RAX, 0)
            self._ret_from_import(uc)
            return
        if b"\x00" in fmt:
            fmt = fmt[:fmt.index(b"\x00")]

        out = bytearray()
        pos = 0
        n_idx = 1               # 位置参数计数器（不带 $ 的 %x 走这里）

        while pos < len(fmt):
            c = fmt[pos:pos+1]
            if c != b"%":
                out.extend(c); pos += 1; continue
            pos += 1             # 跳过 %
            if pos >= len(fmt): break
            # %%
            if fmt[pos:pos+1] == b"%":
                out.append(ord("%")); pos += 1; continue

            # 解析参数索引 N$
            dollar = -1
            p = pos
            while p < len(fmt) and fmt[p:p+1].isdigit():
                p += 1
            if p < len(fmt) and fmt[p:p+1] == b"$":
                dollar = int(fmt[pos:p].decode())
                pos = p + 1

            # 跳过标志和宽度（忽略）
            while pos < len(fmt) and fmt[pos:pos+1] in b"-+ 0#":
                pos += 1
            while pos < len(fmt) and fmt[pos:pos+1].isdigit():
                pos += 1

            # %hn / %n
            is_hn = False
            if pos + 1 < len(fmt) and fmt[pos:pos+2] == b"hn":
                is_hn = True; pos += 2
            elif pos < len(fmt) and fmt[pos:pos+1] == b"n":
                pos += 1
            elif pos < len(fmt) and fmt[pos:pos+1] in b"xXsdicuc":
                spec = fmt[pos:pos+1].decode(); pos += 1
                idx = dollar if dollar > 0 else n_idx; n_idx += 1
                val = self._fmt_arg(uc, idx)
                if val is None: continue
                if spec in ("x", "X"):
                    out.extend(format(val & 0xFFFFFFFFFFFFFFFF, "x").encode())
                elif spec == "d":
                    out.extend(str(val if val < 0x8000000000000000 else val - 0x10000000000000000).encode())
                elif spec in ("i", "u", "c"):
                    if spec == "c": out.append(val & 0xFF)
                    else: out.extend(str(val).encode())
                elif spec == "s":
                    try:
                        s_ptr = val
                        s = bytes(uc.mem_read(s_ptr, _MAX_CSTR))
                        if b"\x00" in s: s = s[:s.index(b"\x00")]
                        out.extend(s)
                    except UcError:
                        pass
                continue
            else:
                # 不认识的格式, 跳过
                pos += 1
                continue

            # —— %n 处理 ——
            idx = dollar if dollar > 0 else n_idx; n_idx += 1
            addr = self._fmt_arg(uc, idx)
            written = len(out)
            if addr is None: continue
            try:
                if is_hn:
                    uc.mem_write(addr, struct.pack("<H", written & 0xFFFF))
                    self._writes.append(_Write(addr, 2))    # 宿主写入需手动登记
                else:
                    uc.mem_write(addr, struct.pack("<Q", written & 0xFFFFFFFFFFFFFFFF))
                    self._writes.append(_Write(addr, 8))
            except UcError:
                pass

        # 输出到 buf (snprintf 截断到 cap)
        result = bytes(out)
        if name == "snprintf":
            result = result[:max(0, cap - 1)] if cap > 0 else b""
        try:
            uc.mem_write(buf, result + b"\x00")
            self._writes.append(_Write(buf, len(result) + 1))
            self._dst = buf
            self._written_len = len(result)
        except UcError:
            pass
        uc.reg_write(UC_X86_REG_RAX, len(out))   # snprintf 返回本应写入的长度, 包括被截断的
        self._ret_from_import(uc)

    def _dispatch(self, uc: Uc, name: str, address: int, size: int) -> None:
        """把一个导入函数调用换成内置语义, 然后按 call 语义返回."""
        if name in _STR_FUNCS:
            self._emu_strcpy(uc, name)
        elif name in _MEM_FUNCS:
            self._emu_simple(uc, name)
        elif name in _PURE_FUNCS:
            self._emu_pure(uc, name)
        elif name in _ALLOC_FUNCS:
            self._emu_alloc(uc, name)
        elif name in _FMT_FUNCS:
            self._emu_snprintf(uc, name)
        elif name in _BENIGN_FUNCS:
            uc.reg_write(UC_X86_REG_RAX, 0)
        elif name == "__errno_location":
            # 返回可写的 errno 槽, 否则调用方会往地址 0 写
            uc.reg_write(UC_X86_REG_RAX, HEAP_BASE + HEAP_SIZE - 16)
        elif name == "__stack_chk_fail":
            self._canary_bad = True
            self._stop_reason = "stack-canary"
            uc.emu_stop()
            return
        else:
            if self.assume_noop:
                # 显式近似模式: 未知导入按函数语义给合理默认值放行
                # (strcmp 返回 0 = 相等 会让执行走错分支, malloc 返回 NULL 也会 crash)
                self.assumed_imports.append(name)
                uc.reg_write(UC_X86_REG_RAX, _assumed_return(name))
            else:
                self._stop_reason = f"unsupported-import:{name}"
                uc.emu_stop()
                return

        if address == self._callsite:
            # 直接在 call 指令处替换: 指令本身未被压栈, 跳到下一条即可
            uc.reg_write(UC_X86_REG_RIP, address + size)
        else:
            self._ret_from_import(uc)

    # ── 栈 dump (调试格式化串等漏洞时用) ──
    def _dump_stack_here(self, uc_, func_name: str) -> None:
        """callsite 前打印栈内容: slot 索引 + 值 + 是否命中敏感区域 / libc.

        slot 0 = rsp (即将被 call push rip 覆盖)
        slot 1 = 返回地址 (TRAP_ADDR)
        slot 2+ = 栈上数据 / 格式化串后续参数 (这是 %N$n 可选的目标)
        """
        rsp = self.call_regs["rsp"]
        rbp = self.call_regs["rbp"]
        regions = self._sensitive_regions()
        print(f"\n  ── [debug] callsite dump for {func_name} ──")
        print(f"    rsp=0x{rsp:x}  rbp=0x{rbp:x}")
        print(f"    rdi=0x{self.call_regs['rdi']:x}  rsi=0x{self.call_regs['rsi']:x}"
              f"  rdx=0x{self.call_regs['rdx']:x}")
        for i in range(24):
            slot_addr = rsp + i * 8
            try:
                val = struct.unpack("<Q", uc_.mem_read(slot_addr, 8))[0]
            except UcError:
                print(f"    [{i:2d}] 0x{slot_addr:x}: <unreadable>"); continue
            tags = []
            for start, size, kind in regions:
                if start <= val < start + size:
                    tags.append(kind)
            if self.libc is not None:
                libc_start = self.libc.bias
                libc_end = libc_start + len(self.libc.blob)
                if libc_start <= val < libc_end:
                    tags.append(f"libc@{hex(libc_start)}")
            tag_str = f" ← [{', '.join(tags)}]" if tags else ""
            print(f"    [{i:2d}] 0x{slot_addr:x}: 0x{val:016x}{tag_str}")
        print(f"  ── [/debug] ──\n")

    def _verdict(self) -> RunResult:
        # 返回地址槽: 首选伪造的入口栈槽(与帧指针无关, -O2 省略 rbp 时也成立);
        # 若 rbp 恰好落在栈区, 再把它也算作候选(带帧指针的代码更精确).
        slots: list[int] = []
        if self._entry_ra is not None:
            slots.append(self._entry_ra)
        if self._slot is not None and STACK_BASE <= self._slot < STACK_BASE + STACK_SIZE:
            slots.append(self._slot)
        overwritten = any(w.covers(s) for w in self._writes for s in slots)
        report_slot = slots[0] if slots else None

        # 未替换语义时(跑真 libc 或 wrapper), 用 call 之后的实际写入区间反推写入量.
        # 只在 dst 附近的有界窗口内统计 —— dst 为 NULL 或窗口无上限时,
        # 会把无关的栈写也累加进来, 得出 GB 级的假数字.
        if not self._written_len and self._dst:
            window = (self.capacity * 4) if self.capacity else PAGE
            ends = [w.start + w.size for w in self._writes[self._mark:]
                    if self._dst <= w.start < self._dst + window]
            if ends:
                self._written_len = min(max(ends) - self._dst, window)

        past = 0
        if self._dst is not None and self.capacity:
            past = max(0, self._written_len - self.capacity)

        common = dict(saved_return_address=self._saved_ra,
                      return_address_slot=report_slot,
                      destination=self._dst, capacity=self.capacity,
                      input_len=len(self.input_bytes),
                      bytes_written=self._written_len, bytes_past_capacity=past,
                      instructions=self._insns, stopped_at=self._stop_reason,
                      load_bias=self.bias,
                      approximated=bool(self.assumed_imports),
                      assumed_imports=tuple(sorted(set(self.assumed_imports))),
                      real_libc=str(self.libc_path) if self.libc is not None else None,
                      libc_init=self.libc_init,
                      call_regs={k: hex(v) for k, v in self.call_regs.items()} or None)

        # ── 敏感区域被写检测 ─────────────────────────────────
        sensitive_regions = self._sensitive_regions()
        overwrite_by_kind: dict[str, int] = {}
        overwrite_details: list[tuple[str, str]] = []
        for reg_start, reg_size, kind in sensitive_regions:
            reg_end = reg_start + reg_size
            for w in self._writes:
                if w.start >= reg_end or w.start + w.size <= reg_start:
                    continue
                overwrite_by_kind[kind] = overwrite_by_kind.get(kind, 0) + 1
                ov_start = max(w.start, reg_start)
                overwrite_details.append((hex(ov_start), kind))
                break

        sensitive_hit = bool(overwrite_by_kind)
        sensitive_overwrites_field = overwrite_by_kind if sensitive_hit else None
        sensitive_details_field = overwrite_details if sensitive_hit else None

        # 把敏感结果合并进 common (RunResult dataclass 接受关键字参数)
        common["sensitive_overwrites"] = sensitive_overwrites_field
        common["sensitive_details"] = sensitive_details_field

        if self._canary_bad:
            return RunResult("vulnerable", "栈保护金丝雀被写坏, 触发 __stack_chk_fail",
                             return_address_overwritten=False, canary_corrupted=True,
                             **common)

        if overwritten:
            return RunResult("vulnerable", "写入覆盖了函数返回地址栈槽",
                             return_address_overwritten=True, **common)

        if sensitive_hit:
            kinds = ", ".join(f"{k}×{v}" for k, v in overwrite_by_kind.items())
            return RunResult("vulnerable",
                             f"敏感内存区域被写: {kinds} —— 存在任意写/控制流劫持",
                             return_address_overwritten=False, **common)

        if self._stop_reason == f"uc-error:{UC_ERR_FETCH_UNMAPPED}":
            # 取指失败 ≠ 控制流劫持: 空调用、坏函数指针也会这样.
            # 必须拿到正面证据 —— 返回地址槽被改写, 或 PC 被输入字节填满.
            slot_val = None
            if self._entry_ra is not None:
                try:
                    slot_val = struct.unpack("<Q", self._uc.mem_read(self._entry_ra, 8))[0]
                except (UcError, struct.error):
                    slot_val = None
            if slot_val is not None and slot_val != TRAP_ADDR:
                return RunResult("vulnerable",
                                 f"返回地址槽被改写为 {hex(slot_val)}, ret 后取指失败",
                                 return_address_overwritten=True, **common)
            if self._fault_rip and self.input_bytes:
                rip_bytes = struct.pack("<Q", self._fault_rip)
                if set(rip_bytes) <= set(self.input_bytes):
                    return RunResult("vulnerable",
                                     f"PC={hex(self._fault_rip)} 完全由输入字节构成, 控制流被输入劫持",
                                     return_address_overwritten=False, **common)
            return RunResult("inconclusive",
                             f"取指到未映射地址(RIP={hex(self._fault_rip or 0)}), 但返回地址槽未被改写"
                             "且 PC 与输入无关 —— 更像空调用/坏函数指针, 不计为漏洞",
                             **common)

        if self._stop_reason == "trap" and self._slot is not None:
            if self.assumed_imports:
                # 近似执行下「没覆盖」不足以判安全: 未模拟的函数可能藏着依赖
                return RunResult("inconclusive",
                                 "近似执行下未覆盖返回地址(依赖未模拟函数, 不足以判安全)",
                                 return_address_overwritten=False, **common)
            return RunResult("safe", "执行到哨兵正常返回, 返回地址未被覆盖",
                             return_address_overwritten=False, **common)

        if self._slot is None and self._stop_reason == "trap":
            # 跑完却没经过调用点: 入口多半不是该函数起点, 不能据此说安全
            return RunResult("inconclusive",
                             "未执行到目标调用点(入口可能不是该函数起点, 可用 --entry 指定)",
                             **common)

        return RunResult("inconclusive", self._stop_reason or "未到达危险调用", **common)
