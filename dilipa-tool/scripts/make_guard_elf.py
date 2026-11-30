"""生成 --guard 测试用 ELF: 含一处「寄存器中转」形态的 strcpy, 留 128 字节 RE 空隙.

覆盖 T1 的新分支（旧 _BUF_RBP_RE 识别不到）:

    sub  rsp, 0x40
    lea  rax, [rbp-0x40]     ; 缓冲区地址先进 rax
    mov  rdi, rax            ; 再搬到第 1 参数寄存器
    call strcpy@plt          ; 容量 = package 0x40 = 64

.text 与 .plt 之间留 GAP_AFTER_TEXT=128 字节空隙，足够注入 43 字节的 wrapper。

验证命令:
  python -m dilipa analyze samples/guard-target.elf        # 应见 strcpy capacity=64 risk=high
  python -m dilipa patch samples/guard-target.elf --guard --out /tmp/g.elf
"""
import struct
from pathlib import Path

TEXT_VADDR = 0x1000
PLT_VADDR = 0x1100
GOT_VADDR = 0x1200
TEXT_OFFSET = 0x40
GAP_AFTER_TEXT = 128            # 留足注入空间（wrapper 43 字节，含对齐余量）

IMPORT_NAMES = ("strcpy",)
CALL_OFFSETS = (0x0F,)          # push(1)+movrbp(3)+sub(4)+lea(4)+mov(3) 之后


def _align(value: int, align: int = 16) -> int:
    return (value + align - 1) // align * align


def _build_text() -> bytearray:
    """push rbp; mov rbp,rsp; sub rsp,0x40; lea rax,[rbp-0x40]; mov rdi,rax; call ...; add rsp,0x40; pop rbp; ret."""
    buf = bytearray()
    buf += b"\x55"                          # push rbp
    buf += b"\x48\x89\xe5"                  # mov rbp, rsp
    buf += b"\x48\x83\xec\x40"              # sub rsp, 0x40
    buf += b"\x48\x8d\x45\xc0"              # lea rax, [rbp-0x40]   ← 寄存器中转形态
    buf += b"\x48\x89\xc7"                  # mov rdi, rax
    buf += b"\xe8\x00\x00\x00\x00"          # call rel32 (稍后填)
    buf += b"\x48\x83\xc4\x40"              # add rsp, 0x40
    buf += b"\x5d"                          # pop rbp
    buf += b"\xc3"                          # ret
    return buf


def _build_plt() -> bytes:
    stubs = bytearray()
    for i, _name in enumerate(IMPORT_NAMES):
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


def _sh(name, sh_type, flags, addr, offset, size, link=0, info=0, align=16, entsize=0) -> bytes:
    return struct.pack("<IIQQQQIIQQ", name, sh_type, flags, addr, offset, size, link, info, align, entsize)


def make(out_path: str) -> None:
    text = _build_text()
    plt = _build_plt()
    got = b"\x00" * 16

    plt_off = _align(TEXT_OFFSET + len(text) + GAP_AFTER_TEXT)
    got_off = _align(plt_off + len(plt))
    dynstr, dynstr_offsets = _build_dynstr()
    dynstr_off = _align(got_off + len(got), 8)
    dynsym_off = _align(dynstr_off + len(dynstr), 8)
    dynsym = _build_dynsym(dynstr_offsets)
    rela_off = _align(dynsym_off + len(dynsym), 8)
    rela = _build_rela()
    shstr_off = _align(rela_off + len(rela), 8)

    shstr = b"\x00.text\x00.plt\x00.got.plt\x00.dynstr\x00.dynsym\x00.rela.plt\x00.shstrtab\x00"
    n_text, n_plt, n_got = 1, 7, 12
    n_dynstr, n_dynsym, n_rela, n_shstr = 21, 29, 37, 47
    shoff = _align(shstr_off + len(shstr), 8)

    # 填充 call 目标（指向 strcpy 的 PLT stub）
    for off, name in zip(CALL_OFFSETS, IMPORT_NAMES):
        call_addr = TEXT_VADDR + off
        target = PLT_VADDR + IMPORT_NAMES.index(name) * 16
        text[off + 1: off + 5] = struct.pack("<i", target - (call_addr + 5))

    e_ident = b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 8
    ehdr = e_ident + struct.pack(
        "<HHIQQQIHHHHHH", 3, 0x3E, 1, TEXT_VADDR, 0, shoff, 0, 64, 0, 0, 64, 8, 7,
    )

    shs = b"\x00" * 64
    shs += _sh(n_text, 1, 6, TEXT_VADDR, TEXT_OFFSET, len(text))
    shs += _sh(n_plt, 1, 6, PLT_VADDR, plt_off, len(plt))
    shs += _sh(n_got, 1, 3, GOT_VADDR, got_off, len(got), align=8, entsize=8)
    shs += _sh(n_dynstr, 3, 2, 0, dynstr_off, len(dynstr), align=1)
    shs += _sh(n_dynsym, 11, 2, 0, dynsym_off, len(dynsym), link=4, info=1, align=8, entsize=24)
    shs += _sh(n_rela, 4, 2, 0, rela_off, len(rela), link=5, info=1, align=8, entsize=24)
    shs += _sh(n_shstr, 3, 0, 0, shstr_off, len(shstr), align=1)

    blob = bytearray(ehdr)
    blob += b"\x00" * (TEXT_OFFSET - len(blob))
    for block, off in (
        (text, TEXT_OFFSET), (plt, plt_off), (got, got_off),
        (dynstr, dynstr_off), (dynsym, dynsym_off), (rela, rela_off), (shstr, shstr_off),
    ):
        if len(blob) > off:
            raise RuntimeError(f"布局重叠: 期望 {off:#x}, 实际 {len(blob):#x}")
        blob += b"\x00" * (off - len(blob))
        blob += block
    blob += b"\x00" * (shoff - len(blob))
    blob += shs

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(bytes(blob))
    print(f"[OK] {out_path}  ({out.stat().st_size} bytes, 空隙 {plt_off - (TEXT_OFFSET + len(text))} 字节)")


if __name__ == "__main__":
    import sys
    make(sys.argv[1] if len(sys.argv) > 1 else "guard-target.elf")
