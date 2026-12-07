"""PE (Windows exe/dll) 最小解析 —— 只用标准库 struct, 不依赖 pefile.

只解析扫描原型需要的内容:
  - COFF / Optional header 基本信息 (machine / bits / image_base / entry)
  - 可执行 section 列表 (IMAGE_SCN_MEM_EXECUTE)
  - 导入表 (DLL + 函数名 + IAT 槽运行时地址)

刻意不做: 重定位 / 资源 / TLS / 延迟导入 / 导出表 / 数字签名.
所有读取都带边界检查 —— 损坏或裁剪过的样本只跳过对应项, 不抛未捕获异常.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


class PeFormatError(RuntimeError):
    """不是合法 PE, 或关键头部损坏到无法继续."""


# IMAGE_FILE_MACHINE → (arch 名, 位数)
_MACHINE_MAP: dict[int, tuple[str, int]] = {
    0x014C: ("i386", 32),
    0x8664: ("x86-64", 64),
    0xAA64: ("ARM64", 64),
    0x01C0: ("ARM", 32),
    0x01C4: ("ARM", 32),
}

_IMAGE_SCN_MEM_EXECUTE = 0x20000000
_PE32_MAGIC = 0x10B
_PE32_PLUS_MAGIC = 0x20B


@dataclass
class PeSection:
    name: str
    virtual_address: int     # RVA
    virtual_size: int
    raw_offset: int
    raw_size: int
    characteristics: int
    data: bytes

    @property
    def executable(self) -> bool:
        return bool(self.characteristics & _IMAGE_SCN_MEM_EXECUTE)

    def span(self) -> int:
        """映射长度: VirtualSize 与 RawSize 取大 (装载时按段/页对齐)."""
        return max(self.virtual_size, self.raw_size)


@dataclass
class PeImport:
    dll: str
    func: str
    iat_addr: int            # 运行时地址 = image_base + FirstThunk + index*ptrsize


@dataclass
class PeInfo:
    path: str
    machine: int
    arch: str
    bits: int
    image_base: int
    entry: int               # 运行时入口地址 (image_base + AddressOfEntryPoint)
    sections: list[PeSection] = field(default_factory=list)
    imports: list[PeImport] = field(default_factory=list)
    iat: dict[int, str] = field(default_factory=dict)   # IAT 槽地址 → 函数名
    is_dotnet: bool = False  # DataDirectory[14] 非零 → 托管程序 (.NET)

    @property
    def exec_sections(self) -> list[PeSection]:
        return [s for s in self.sections if s.executable and s.data]


def _u16(data: bytes, off: int) -> Optional[int]:
    if off < 0 or off + 2 > len(data):
        return None
    return struct.unpack_from("<H", data, off)[0]


def _u32(data: bytes, off: int) -> Optional[int]:
    if off < 0 or off + 4 > len(data):
        return None
    return struct.unpack_from("<I", data, off)[0]


def _u64(data: bytes, off: int) -> Optional[int]:
    if off < 0 or off + 8 > len(data):
        return None
    return struct.unpack_from("<Q", data, off)[0]


def _cstr(data: bytes, off: int, limit: int = 256) -> str:
    if off < 0 or off >= len(data):
        return ""
    end = data.find(b"\x00", off, min(len(data), off + limit))
    if end < 0:
        end = min(len(data), off + limit)
    return data[off:end].decode("latin1", "replace")


def parse_pe(path: str | Path) -> PeInfo:
    """解析 PE 头 / 段表 / 导入表. 失败抛 PeFormatError."""
    p = Path(path)
    data = p.read_bytes()

    if len(data) < 0x40 or data[:2] != b"MZ":
        raise PeFormatError("不是 PE: 缺少 MZ (DOS) 头")

    pe_off = _u32(data, 0x3C)
    if pe_off is None or data[pe_off:pe_off + 4] != b"PE\x00\x00":
        raise PeFormatError("不是 PE: 缺少 'PE\\0\\0' 签名")

    coff = pe_off + 4
    machine = _u16(data, coff)
    num_sections = _u16(data, coff + 2) or 0
    size_opt = _u16(data, coff + 16) or 0
    if machine is None:
        raise PeFormatError("COFF 头损坏")

    opt = coff + 20
    magic = _u16(data, opt)
    if magic == _PE32_MAGIC:
        bits = 32
    elif magic == _PE32_PLUS_MAGIC:
        bits = 64
    else:
        raise PeFormatError(f"未知 Optional header magic: {magic!r}")

    entry_rva = _u32(data, opt + 16) or 0
    if bits == 32:
        image_base = _u32(data, opt + 28) or 0
        num_dirs = _u32(data, opt + 92) or 0
        dir_off = opt + 96
    else:
        image_base = _u64(data, opt + 24) or 0
        num_dirs = _u32(data, opt + 108) or 0
        dir_off = opt + 112

    arch, arch_bits = _MACHINE_MAP.get(machine, (f"mach-{machine:#x}", bits))
    bits = arch_bits

    info = PeInfo(
        path=str(p),
        machine=machine,
        arch=arch,
        bits=bits,
        image_base=image_base,
        entry=image_base + entry_rva,
    )

    # ── 段表 ──
    sec_off = opt + size_opt
    for i in range(min(num_sections, 96)):      # 防异常样本: 段数上限
        base = sec_off + i * 40
        if base + 40 > len(data):
            break
        raw = data[base:base + 40]
        name = raw[:8].rstrip(b"\x00").decode("latin1", "replace")
        vsize = struct.unpack_from("<I", raw, 8)[0]
        vaddr = struct.unpack_from("<I", raw, 12)[0]
        raw_size = struct.unpack_from("<I", raw, 16)[0]
        raw_off = struct.unpack_from("<I", raw, 20)[0]
        chars = struct.unpack_from("<I", raw, 36)[0]
        chunk = data[raw_off:raw_off + raw_size] if raw_size else b""
        info.sections.append(PeSection(
            name=name, virtual_address=vaddr, virtual_size=vsize,
            raw_offset=raw_off, raw_size=raw_size, characteristics=chars,
            data=chunk,
        ))

    def _rva_to_off(rva: int) -> Optional[int]:
        for s in info.sections:
            if s.virtual_address <= rva < s.virtual_address + s.span():
                delta = rva - s.virtual_address
                if delta < s.raw_size:
                    return s.raw_offset + delta
                return None          # 落在未初始化区 (.bss 类)
        return None

    # ── 导入表 (DataDirectory[1]) ──
    if num_dirs > 1:
        imp_rva = _u32(data, dir_off + 8)
        if imp_rva:
            _parse_imports(data, info, imp_rva, _rva_to_off, bits)

    # ── CLR (.NET) 检测: DataDirectory[14] 指向 CLR Runtime Header ──
    if num_dirs > 14:
        info.is_dotnet = bool(_u32(data, dir_off + 14 * 8))

    return info


def _parse_imports(data: bytes, info: PeInfo, imp_rva: int,
                   rva_to_off, bits: int) -> None:
    ptr = 8 if bits == 64 else 4
    desc_off = rva_to_off(imp_rva)
    if desc_off is None:
        return

    for i in range(512):                          # descriptor 上限, 防死循环
        base = desc_off + i * 20
        if base + 20 > len(data):
            break
        oft, _ts, _fwd, name_rva, ft = struct.unpack_from("<IIIII", data, base)
        if not (oft or name_rva or ft):
            break                                 # 全零 descriptor 结束

        dll = _cstr(data, rva_to_off(name_rva) or -1) or "<unknown>"
        ilt_rva = oft or ft
        ilt_off = rva_to_off(ilt_rva)
        if ilt_off is None:
            continue

        for idx in range(4096):                   # thunk 上限
            toff = ilt_off + idx * ptr
            thunk = _u64(data, toff) if ptr == 8 else _u32(data, toff)
            if thunk is None or thunk == 0:
                break
            high_bit = 1 << (ptr * 8 - 1)
            if thunk & high_bit:
                func = f"#{thunk & 0xFFFF}"       # 按序号导入
            else:
                hint_name_off = rva_to_off(thunk & (high_bit - 1))
                if hint_name_off is None:
                    continue
                func = _cstr(data, hint_name_off + 2)   # 跳过 2 字节 Hint

            iat_addr = info.image_base + ft + idx * ptr
            imp = PeImport(dll=dll, func=func, iat_addr=iat_addr)
            info.imports.append(imp)
            info.iat[iat_addr] = func
