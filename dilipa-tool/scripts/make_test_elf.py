"""生成一个可用于端到端测试的 x86-64 ELF64 fixture.

与旧版本不同, 这个 fixture 带有真实的动态链接结构:
  .text      — 含 call strcpy@plt / call scanf@plt / call strncpy@plt
  .plt       — 3 个 `ff 25 disp32` stub
  .got.plt   — 3 个对应 GOT 槽位
  .dynsym    — strcpy / scanf / strncpy
  .dynstr    — 符号名字符串表
  .rela.plt  — GOT 地址 ↔ 符号索引

这样 Dilipa 才能完整跑通:
  analyze 用 relocation 解析出函数名 → patch 改写 call rel32 → verify 差分校验.
"""
import struct
from pathlib import Path

TEXT_VADDR = 0x1000
PLT_VADDR = 0x1100
GOT_VADDR = 0x1200
TEXT_OFFSET = 0x40

# .text 中的 call 位置 (文件内相对偏移 / 虚拟地址 = TEXT_VADDR + off)
CALL_OFFSETS = (0x0C, 0x15, 0x1E)
IMPORT_NAMES = ("strcpy", "scanf", "strncpy")


def _align(value: int, align: int = 16) -> int:
    return (value + align - 1) // align * align


def _build_text() -> bytearray:
    """构造 .text: 一个带 0x40 栈帧的函数, 三次调用不同导入函数."""
    buf = bytearray()
    buf += b"\x55"                    # push rbp
    buf += b"\x48\x89\xe5"            # mov rbp, rsp
    buf += b"\x48\x83\xec\x40"        # sub rsp, 0x40
    for _ in CALL_OFFSETS:
        buf += b"\x48\x8d\x7d\xe0"    # lea rdi, [rbp - 0x20]
        buf += b"\xe8\x00\x00\x00\x00"  # call rel32 (稍后填)
    buf += b"\x48\x83\xc4\x40"        # add rsp, 0x40
    buf += b"\x5d"                    # pop rbp
    buf += b"\xc3"                    # ret
    return buf


def _build_plt() -> bytes:
    """每个 stub: ff 25 <disp32> (= jmp qword ptr [rip+disp32]) + 8 字节填充."""
    stubs = bytearray()
    for i in range(len(IMPORT_NAMES)):
        stub_addr = PLT_VADDR + i * 16
        got_addr = GOT_VADDR + (i + 1) * 8
        disp = got_addr - (stub_addr + 6)
        stubs += b"\xff\x25" + struct.pack("<i", disp) + b"\x00" * 10
    return bytes(stubs)


def _build_dynstr() -> tuple[bytes, dict[str, int]]:
    data = b"\x00"
    offsets: dict[str, int] = {}
    for name in IMPORT_NAMES:
        offsets[name] = len(data)
        data += name.encode() + b"\x00"
    return data, offsets


def _build_dynsym(dynstr_offsets: dict[str, int]) -> bytes:
    def sym(name_off: int) -> bytes:
        # st_name, st_info(0x12 = GLOBAL FUNC), st_other, st_shndx(0=UNDEF),
        # st_value, st_size
        return struct.pack("<IBBHQQ", name_off, 0x12, 0, 0, 0, 0)

    out = b"\x00" * 24
    for name in IMPORT_NAMES:
        out += sym(dynstr_offsets[name])
    return out


def _build_rela() -> bytes:
    out = b""
    for i in range(len(IMPORT_NAMES)):
        r_offset = GOT_VADDR + (i + 1) * 8
        r_info = ((i + 1) << 32) | 7   # R_X86_64_JUMP_SLOT
        out += struct.pack("<QQq", r_offset, r_info, 0)
    return out


def _section_header(name, sh_type, flags, addr, offset, size, link=0, info=0, align=16, entsize=0) -> bytes:
    return struct.pack(
        "<IIQQQQIIQQ",
        name, sh_type, flags, addr, offset, size, link, info, align, entsize,
    )


def make_elf64_with_calls(out_path: str) -> None:
    text = _build_text()
    plt = _build_plt()
    got = b"\x00" * 32

    # 先算各段文件偏移
    plt_off = _align(TEXT_OFFSET + len(text))
    got_off = _align(plt_off + len(plt))
    dynstr_off = _align(got_off + len(got), 8)
    dynstr, dynstr_offsets = _build_dynstr()
    dynsym_off = _align(dynstr_off + len(dynstr), 8)
    dynsym = _build_dynsym(dynstr_offsets)
    rela_off = _align(dynsym_off + len(dynsym), 8)
    rela = _build_rela()
    shstr_off = _align(rela_off + len(rela), 8)

    shstr = b"\x00.text\x00.plt\x00.got.plt\x00.dynstr\x00.dynsym\x00.rela.plt\x00.shstrtab\x00"
    name_text, name_plt, name_got = 1, 7, 12
    name_dynstr, name_dynsym, name_rela, name_shstr = 21, 29, 37, 47

    shoff = _align(shstr_off + len(shstr), 8)

    # 填充 .text 里三处 call 的 rel32
    for off, name in zip(CALL_OFFSETS, IMPORT_NAMES):
        call_addr = TEXT_VADDR + off
        target = PLT_VADDR + IMPORT_NAMES.index(name) * 16
        rel32 = target - (call_addr + 5)
        text[off + 1:off + 5] = struct.pack("<i", rel32)

    # ELF header
    e_ident = b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 8
    ehdr = e_ident + struct.pack(
        "<HHIQQQIHHHHHH",
        3,        # ET_DYN
        0x3E,     # EM_X86_64
        1,        # e_version
        TEXT_VADDR,
        0,        # e_phoff
        shoff,
        0,        # e_flags
        64, 0, 0, 64, 8, 7,
    )

    section_headers = b"\x00" * 64
    section_headers += _section_header(name_text, 1, 6, TEXT_VADDR, TEXT_OFFSET, len(text))
    section_headers += _section_header(name_plt, 1, 6, PLT_VADDR, plt_off, len(plt))
    section_headers += _section_header(name_got, 1, 3, GOT_VADDR, got_off, len(got), align=8, entsize=8)
    section_headers += _section_header(name_dynstr, 3, 2, 0, dynstr_off, len(dynstr), align=1)
    section_headers += _section_header(name_dynsym, 11, 2, 0, dynsym_off, len(dynsym), link=4, info=1, align=8, entsize=24)
    section_headers += _section_header(name_rela, 4, 2, 0, rela_off, len(rela), link=5, info=1, align=8, entsize=24)
    section_headers += _section_header(name_shstr, 3, 0, 0, shstr_off, len(shstr), align=1)

    blob = bytearray(ehdr)
    blob += b"\x00" * (TEXT_OFFSET - len(blob))
    for block, off in ((text, TEXT_OFFSET), (plt, plt_off), (got, got_off),
                       (dynstr, dynstr_off), (dynsym, dynsym_off), (rela, rela_off),
                       (shstr, shstr_off)):
        if len(blob) > off:
            raise RuntimeError(f"布局重叠: 期望偏移 {off}, 实际 {len(blob)}")
        blob += b"\x00" * (off - len(blob))
        blob += block
    blob += b"\x00" * (shoff - len(blob))
    blob += section_headers

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(bytes(blob))
    print(f"[✓] 生成测试 ELF: {out_path}  ({out.stat().st_size} bytes)")


if __name__ == "__main__":
    make_elf64_with_calls(str(Path(__file__).parent.parent / "samples" / "test-minimal.elf"))
