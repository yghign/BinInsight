"""生成测试 ELF fixtures: test-minimal.elf + danger-fixture.elf."""
import struct
from pathlib import Path

TEXT_VADDR = 0x1000
PLT_VADDR = 0x1100
GOT_VADDR = 0x1200
TEXT_OFFSET = 0x40


def _align(value: int, align: int = 16) -> int:
    return (value + align - 1) // align * align


def _section_header(name, sh_type, flags, addr, offset, size,
                    link=0, info=0, align=16, entsize=0) -> bytes:
    return struct.pack(
        "<IIQQQQIIQQ",
        name, sh_type, flags, addr, offset, size, link, info, align, entsize,
    )


def _build_plt(imports: tuple[str, ...]) -> bytes:
    stubs = bytearray()
    for i in range(len(imports)):
        stub_addr = PLT_VADDR + i * 16
        got_addr = GOT_VADDR + (i + 1) * 8
        disp = got_addr - (stub_addr + 6)
        stubs += b"\xff\x25" + struct.pack("<i", disp) + b"\x00" * 10
    return bytes(stubs)


def _build_dynsym(imports: tuple[str, ...], dynstr: bytes) -> bytes:
    def sym(name_off: int) -> bytes:
        return struct.pack("<IBBHQQ", name_off, 0x12, 0, 0, 0, 0)

    out = b"\x00" * 24   # null symbol
    for name in imports:
        idx = dynstr.find(name.encode())
        out += sym(idx)
    return out


def _build_rela(n: int) -> bytes:
    out = b""
    for i in range(n):
        r_offset = GOT_VADDR + (i + 1) * 8
        r_info = ((i + 1) << 32) | 7   # R_X86_64_JUMP_SLOT
        out += struct.pack("<QQq", r_offset, r_info, 0)
    return out


def _build_dynstr(imports: tuple[str, ...]) -> bytes:
    data = b"\x00"
    for name in imports:
        data += name.encode() + b"\x00"
    return data


# ──────────────────────────────────────────────────────────────
# 1. test-minimal.elf (保持不变, 3 call: strcpy/scanf/strncpy)
# ──────────────────────────────────────────────────────────────
def make_elf64_with_calls(out_path: str) -> None:
    imports = ("strcpy", "scanf", "strncpy")

    text = bytearray()
    text += b"\x55"                    # push rbp
    text += b"\x48\x89\xe5"            # mov rbp, rsp
    text += b"\x48\x83\xec\x40"        # sub rsp, 0x40
    text += b"\x48\x8d\x7d\xe0"        # lea rdi, [rbp - 0x20]
    text += b"\xe8\x00\x00\x00\x00"    # call rel32
    text += b"\x48\x8d\x7d\xe0"        # lea rdi, [rbp - 0x20]
    text += b"\xe8\x00\x00\x00\x00"    # call rel32
    text += b"\x48\x8d\x7d\xe0"        # lea rdi, [rbp - 0x20]
    text += b"\xe8\x00\x00\x00\x00"    # call rel32
    text += b"\x48\x83\xc4\x40"        # add rsp, 0x40
    text += b"\x5d"                    # pop rbp
    text += b"\xc3"                    # ret

    # 填 call rel32
    call_offs = (0x0C, 0x15, 0x1E)
    for call_off, name in zip(call_offs, imports):
        call_addr = TEXT_VADDR + call_off
        plt_stub = PLT_VADDR + imports.index(name) * 16
        rel32 = plt_stub - (call_addr + 5)
        text[call_off + 1 : call_off + 5] = struct.pack("<i", rel32)

    _write_elf(out_path, imports, text)
    print(f"[✓] 生成 test-minimal.elf: {out_path}  ({Path(out_path).stat().st_size} bytes)")


# ──────────────────────────────────────────────────────────────
# 2. danger-fixture.elf (6 prove_supported 危险函数)
# ──────────────────────────────────────────────────────────────
def make_danger_fixture(out_path: str) -> None:
    """覆盖: gets, strcpy, memmove, memcpy, stpcpy, snprintf."""
    imports = ("gets", "strcpy", "memmove", "memcpy", "stpcpy", "snprintf")

    # x86-64 指令编码 (字节数):
    #   push rbp           = 1  (0x55)
    #   mov rbp, rsp       = 3  (0x48 0x89 0xe5)
    #   sub rsp, 0x80      = 4  (0x48 0x83 0xec 0x80)
    #   lea rdi, [rbp-0x40]= 4  (0x48 0x8d 0x7d 0xc0)
    #   lea rsi, [rbp-0x60]= 4  (0x48 0x8d 0x75 0xa0)
    #   mov rax, imm32     = 7  (0x48 0xc7 0xc0 + imm32)
    #   call rel32         = 5  (0xe8 + imm32)
    #   add rsp, 0x80      = 4  (0x48 0x83 0xc4 0x80)
    #   pop rbp            = 1  (0x5d)
    #   ret                = 1  (0xc3)

    text = bytearray()
    text += b"\x55"                    # +1
    text += b"\x48\x89\xe5"            # +3  (total: 4)
    text += b"\x48\x83\xec\x80"        # +4  (total: 8 = prologue)

    # 第 1 个: gets → lea rdi + call (4 + 5 = 9)   call@off=12 = 0xc
    text += b"\x48\x8d\x7d\xc0" + b"\xe8\x00\x00\x00\x00"
    # 第 2 个: strcpy → 同上 (call@off=8+9+4+5=26 = 0x1a)
    text += b"\x48\x8d\x7d\xc0" + b"\xe8\x00\x00\x00\x00"
    # 第 3 个: memmove → lea rdi(4) + lea rsi(4) + mov rax,0x40(7) + call(5) = 20
    text += b"\x48\x8d\x7d\xc0" + b"\x48\x8d\x75\xa0" + b"\x48\xc7\xc0\x40\x00\x00\x00" + b"\xe8\x00\x00\x00\x00"
    # 第 4 个: memcpy → 同上 20
    text += b"\x48\x8d\x7d\xc0" + b"\x48\x8d\x75\xa0" + b"\x48\xc7\xc0\x40\x00\x00\x00" + b"\xe8\x00\x00\x00\x00"
    # 第 5 个: stpcpy → 9
    text += b"\x48\x8d\x7d\xc0" + b"\xe8\x00\x00\x00\x00"
    # 第 6 个: snprintf(buf, 0x20, fmtstr)
    # rdi=buf (prove 会覆盖), rsi=0x20 (capacity), rdx=fmtstr (prove 用 --input-reg rdx 覆盖)
    text += b"\x48\x8d\x7d\xc0"              # lea rdi, [rbp-0x40]  (buf)
    text += b"\x48\xc7\xc6\x20\x00\x00\x00"  # mov rsi, 0x20        (capacity)
    text += b"\x48\x8d\x55\xa0"              # lea rdx, [rbp-0x60]  (fmtstr, prove 覆盖)
    text += b"\xe8\x00\x00\x00\x00"          # call rel32  (4+7+4+5=20 bytes)

    text += b"\x48\x83\xc4\x80"        # add rsp, 0x80
    text += b"\x5d"                    # pop rbp
    text += b"\xc3"                    # ret

    # 现在计算每个 call 指令的精确偏移 (相对于 text[0])
    # 遍历重建一遍算位置 (避免硬编码算错)
    pos = 8   # prologue
    call_rel32_offsets = []
    for name in imports:
        pos += 4   # lea rdi
        if name in ("memmove", "memcpy", "snprintf"):
            pos += 4 + 7   # lea rsi + mov rax, imm32
        # call rel32 在 pos (call opcode 0xe8)
        call_rel32_offsets.append(pos + 1)   # rel32 在 opcode 后 +1 字节
        pos += 5   # call rel32

    print(f"  call rel32 偏移 (文件内): {[f'0x{x:x}' for x in call_rel32_offsets]}")
    for i, (name, rel_off) in enumerate(zip(imports, call_rel32_offsets)):
        call_opcode_addr = TEXT_VADDR + rel_off - 1
        plt_stub = PLT_VADDR + i * 16
        rel32 = plt_stub - (call_opcode_addr + 5)
        text[rel_off : rel_off + 4] = struct.pack("<i", rel32)

    _write_elf(out_path, imports, text)
    print(f"[✓] 生成 danger-fixture.elf: {out_path}  ({Path(out_path).stat().st_size} bytes)")
    print(f"    imports: {', '.join(imports)}")


# ──────────────────────────────────────────────────────────────
# 公共 ELF 构建
# ──────────────────────────────────────────────────────────────
def _write_elf(out_path: str, imports: tuple[str, ...], text: bytearray) -> None:
    n = len(imports)
    plt = _build_plt(imports)
    got = b"\x00" * 8 * (n + 1)
    dynstr = _build_dynstr(imports)
    dynsym = _build_dynsym(imports, dynstr)
    rela = _build_rela(n)

    plt_off = _align(TEXT_OFFSET + len(text))
    got_off = _align(plt_off + len(plt))
    dynstr_off = _align(got_off + len(got), 8)
    dynsym_off = _align(dynstr_off + len(dynstr), 8)
    rela_off = _align(dynsym_off + len(dynsym), 8)
    shstr_off = _align(rela_off + len(rela), 8)

    shstr = b"\x00.text\x00.plt\x00.got.plt\x00.dynstr\x00.dynsym\x00.rela.plt\x00.shstrtab\x00"
    shoff = _align(shstr_off + len(shstr), 8)

    e_ident = b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 8
    ehdr = e_ident + struct.pack(
        "<HHIQQQIHHHHHH", 3, 0x3E, 1, TEXT_VADDR, 0, shoff, 0,
        64, 0, 0, 64, 8, 7,
    )

    # section name offsets into shstr
    sh_names = {"": 0, ".text": 1, ".plt": 7, ".got.plt": 12,
                ".dynstr": 21, ".dynsym": 29, ".rela.plt": 37, ".shstrtab": 47}

    section_headers = b"\x00" * 64  # SHT_NULL
    section_headers += _section_header(sh_names[".text"],    1, 6, TEXT_VADDR, TEXT_OFFSET, len(text))
    section_headers += _section_header(sh_names[".plt"],     1, 6, PLT_VADDR,  plt_off,    len(plt))
    section_headers += _section_header(sh_names[".got.plt"], 1, 3, GOT_VADDR,  got_off,    len(got),  align=8, entsize=8)
    section_headers += _section_header(sh_names[".dynstr"],  3, 2, 0,          dynstr_off, len(dynstr), align=1)
    section_headers += _section_header(sh_names[".dynsym"],  11, 2, 0,          dynsym_off, len(dynsym),
                                        link=4, info=1, align=8, entsize=24)
    section_headers += _section_header(sh_names[".rela.plt"], 4, 2, 0,          rela_off,   len(rela),
                                        link=5, info=1, align=8, entsize=24)
    section_headers += _section_header(sh_names[".shstrtab"],3, 0, 0,          shstr_off,  len(shstr), align=1)

    blob = bytearray(ehdr)
    blob += b"\x00" * (TEXT_OFFSET - len(blob))
    blocks = [
        (bytes(text), TEXT_OFFSET),
        (plt,        plt_off),
        (got,        got_off),
        (dynstr,     dynstr_off),
        (dynsym,     dynsym_off),
        (rela,       rela_off),
        (shstr,      shstr_off),
    ]
    for block, off in blocks:
        if len(blob) > off:
            raise RuntimeError(f"布局重叠 @ off={off}")
        blob += b"\x00" * (off - len(blob))
        blob += block
    blob += b"\x00" * (shoff - len(blob))
    blob += section_headers

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(bytes(blob))


if __name__ == "__main__":
    samples_dir = Path(__file__).parent.parent / "samples"
    make_danger_fixture(str(samples_dir / "danger-fixture.elf"))
