"""生成 -fno-plt 风格测试 ELF: 库函数调用走 `call qword ptr [rip+disp]` 直接读 GOT.

对应现实: Alpine/musl 的 coreutils 没有 .plt, 全部库函数调用是 `ff 15 <disp32>`
(call qword ptr [rip+disp]) 直接读 GOT 槽; GOT 槽由 .rela.dyn 的 R_X86_64_GLOB_DAT
(类型 6) 重定位填写. 旧版 dilipa 把间接调用一律跳过 → 在这类二进制上几乎识别不到 call.

本 fixture:
  * .text 放 3 处 `ff 15` (call [rip+disp]) 分别指向 3 个 GOT 槽 (strcpy/printf/strcat)
  * .rela.dyn 放 3 条 GLOB_DAT(6), r_offset = 对应 GOT 槽, 符号来自 .dynsym
  * 无 .plt (这就是 -fno-plt 的本质)
  * strcpy 是危险函数, 便于验证「危险调用识别 + risk」

验证命令:
  python -m dilipa analyze samples/noplt-target.elf    # 应解析出 strcpy/printf/strcat, strcpy 危险
"""
import struct
from pathlib import Path

TEXT_VADDR = 0x1000
GOT_VADDR = 0x1200
TEXT_OFFSET = 0x40

IMPORT_NAMES = ("strcpy", "printf", "strcat")   # 3 个符号名 (strcpy/strcat 危险)
# 每处 call 前的 lea rdi,[rbp-0x20] 起始偏移 (push1+movrbp3+sub4=8 起, 每块 lea4+call6=10)
CALL_OFFSETS = (0x0C, 0x16, 0x20)   # ff 15 指令在 text 内的偏移 (8+4, 18+4, 28+4)
GLOB_DAT = 6                        # R_X86_64_GLOB_DAT


def _align(value: int, align: int = 16) -> int:
    return (value + align - 1) // align * align


def _got_slot(i: int) -> int:
    return GOT_VADDR + (i + 1) * 8   # 跳过 slot 0


def _build_text() -> bytearray:
    """push rbp; mov rbp,rsp; sub rsp,0x40; 3×(lea rdi,[rbp-0x20]; call [rip+disp]); add rsp,0x40; pop rbp; ret."""
    buf = bytearray()
    buf += b"\x55"                       # push rbp
    buf += b"\x48\x89\xe5"               # mov rbp, rsp
    buf += b"\x48\x83\xec\x40"           # sub rsp, 0x40
    for _ in CALL_OFFSETS:
        buf += b"\x48\x8d\x7d\xe0"       # lea rdi, [rbp-0x20]
        buf += b"\xff\x15\x00\x00\x00\x00"   # call qword ptr [rip+disp32] (稍后填)
    buf += b"\x48\x83\xc4\x40"           # add rsp, 0x40
    buf += b"\x5d"                       # pop rbp
    buf += b"\xc3"                       # ret
    return buf


def _build_dynstr() -> tuple[bytes, dict[str, int]]:
    data = b"\x00"
    offsets: dict[str, int] = {}
    for name in IMPORT_NAMES:
        offsets[name] = len(data)
        data += name.encode() + b"\x00"
    return data, offsets


def _build_dynsym(dynstr_offsets: dict[str, int]) -> bytes:
    def sym(name_off: int) -> bytes:
        # st_name, st_info(0x12=GLOBAL FUNC), st_other, st_shndx(0=UNDEF), st_value, st_size
        return struct.pack("<IBBHQQ", name_off, 0x12, 0, 0, 0, 0)

    out = b"\x00" * 24
    for name in IMPORT_NAMES:
        out += sym(dynstr_offsets[name])
    return out


def _build_rela_dyn() -> bytes:
    """3 条 R_X86_64_GLOB_DAT: r_offset=GOT 槽, r_info=(symidx<<32)|6, addend=0."""
    out = b""
    for i in range(len(IMPORT_NAMES)):
        r_offset = _got_slot(i)
        r_info = ((i + 1) << 32) | GLOB_DAT   # symidx i+1 (0 是 null)
        out += struct.pack("<QQq", r_offset, r_info, 0)
    return out


def _sh(name, sh_type, flags, addr, offset, size, link=0, info=0, align=16, entsize=0) -> bytes:
    return struct.pack("<IIQQQQIIQQ", name, sh_type, flags, addr, offset, size, link, info, align, entsize)


def make(out_path: str) -> None:
    text = _build_text()
    got = b"\x00" * 32   # 3 个有效槽 + 余量

    # 回填 3 处 call 的 rip 相对位移: disp = got_slot - (call_addr + 6)
    for i, off in enumerate(CALL_OFFSETS):
        call_addr = TEXT_VADDR + off
        disp = _got_slot(i) - (call_addr + 6)
        text[off + 2: off + 6] = struct.pack("<i", disp)

    dynstr, dynstr_offsets = _build_dynstr()
    dynsym = _build_dynsym(dynstr_offsets)
    rela = _build_rela_dyn()

    text_off = TEXT_OFFSET
    got_off = _align(text_off + len(text))
    dynstr_off = _align(got_off + len(got), 8)
    dynsym_off = _align(dynstr_off + len(dynstr), 8)
    rela_off = _align(dynsym_off + len(dynsym), 8)
    shstr_off = _align(rela_off + len(rela), 8)

    shstr = b"\x00.text\x00.got\x00.dynstr\x00.dynsym\x00.rela.dyn\x00.shstrtab\x00"
    n_text, n_got, n_dynstr, n_dynsym, n_rela, n_shstr = 1, 7, 12, 20, 28, 38
    shoff = _align(shstr_off + len(shstr), 8)

    e_ident = b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 8
    ehdr = e_ident + struct.pack(
        "<HHIQQQIHHHHHH", 3, 0x3E, 1, TEXT_VADDR, 0, shoff, 0, 64, 0, 0, 64, 7, 6,
    )

    # 小节索引: 0 null,1 text,2 got,3 dynstr,4 dynsym,5 rela.dyn,6 shstrtab
    shs = b"\x00" * 64
    shs += _sh(n_text, 1, 6, TEXT_VADDR, text_off, len(text))                       # .text (ALLOC|EXEC)
    shs += _sh(n_got, 1, 3, GOT_VADDR, got_off, len(got), align=8, entsize=8)        # .got (ALLOC|WRITE)
    shs += _sh(n_dynstr, 3, 2, 0, dynstr_off, len(dynstr), align=1)                  # .dynstr
    shs += _sh(n_dynsym, 11, 2, 0, dynsym_off, len(dynsym), link=3, info=1, align=8, entsize=24)  # .dynsym
    shs += _sh(n_rela, 4, 2, 0, rela_off, len(rela), link=4, info=0, align=8, entsize=24)         # .rela.dyn
    shs += _sh(n_shstr, 3, 0, 0, shstr_off, len(shstr), align=1)                    # .shstrtab

    blob = bytearray(ehdr)
    blob += b"\x00" * (TEXT_OFFSET - len(blob))
    for block, off in (
        (text, text_off), (got, got_off), (dynstr, dynstr_off),
        (dynsym, dynsym_off), (rela, rela_off), (shstr, shstr_off),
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
    print(f"[OK] {out_path}  ({out.stat().st_size} bytes, 3 处 call [rip+disp], 无 .plt)")


if __name__ == "__main__":
    import sys
    make(sys.argv[1] if len(sys.argv) > 1 else "noplt-target.elf")
