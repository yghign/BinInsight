"""生成 CET 风格测试 ELF: `.plt.sec` 每项 `endbr64; jmp [rip+got]`, call 跳 entry 起点.

对应现实: 现代 Ubuntu(cet) 的 .plt.sec 条目是 16 字节:
    00: f3 0f 1e fa   endbr64            ← call 实际落在这里（先执行 endbr64）
    04: ff 25 <disp32> jmp [rip+disp]     ← pwntools 的 elf.plt 记录的是这个地址(entry+4)
所以 call 目标(entry 起点) 与 pwntools 的 stub 地址恒差 4——这正是要修的 bug。

本 fixture 让 .text 的 call 指向 **entry 起点**(endbr64), 用于验证 pltmap 的双登记:
entry_start 与 jmp_addr(entry+4) 都应能解析成同一个函数名。
"""
import struct
from pathlib import Path

TEXT_VADDR = 0x1000
PLTSEC_VADDR = 0x1100
GOT_VADDR = 0x1200
TEXT_OFFSET = 0x40

IMPORT_NAMES = ("strcpy", "printf", "strcat")
ENTRY = 16                      # .plt.sec 每项 16 字节
# .text 里 3 处 call 的相对偏移: push1+movrbp3+sub4=8 起, 每块 lea4+call5=9
CALL_OFFSETS = (0x0C, 0x15, 0x1E)


def _align(v: int, a: int = 16) -> int:
    return (v + a - 1) // a * a


def _got_slot(i: int) -> int:
    return GOT_VADDR + (i + 1) * 8


def _build_text() -> bytearray:
    buf = bytearray()
    buf += b"\x55"                    # push rbp
    buf += b"\x48\x89\xe5"            # mov rbp, rsp
    buf += b"\x48\x83\xec\x40"        # sub rsp, 0x40
    for _ in CALL_OFFSETS:
        buf += b"\x48\x8d\x7d\xe0"    # lea rdi, [rbp-0x20]
        buf += b"\xe8\x00\x00\x00\x00"  # call rel32 (稍后填)
    buf += b"\x48\x83\xc4\x40"        # add rsp, 0x40
    buf += b"\x5d"                    # pop rbp
    buf += b"\xc3"                    # ret
    return buf


def _build_pltsec() -> bytes:
    """每项: endbr64(4) + ff 25 disp32(6) + 6 pad = 16. disp 使 jmp 读 .got 槽."""
    out = bytearray()
    for i in range(len(IMPORT_NAMES)):
        entry = PLTSEC_VADDR + i * ENTRY
        got = _got_slot(i)
        # jmp 起点 = entry+4; RIP 基准 = entry+4+6 = entry+10
        disp = got - (entry + 10)
        item = b"\xf3\x0f\x1e\xfa" + b"\xff\x25" + struct.pack("<i", disp)
        out += item + b"\x00" * (ENTRY - len(item))
    return bytes(out)


def _build_dynstr() -> tuple[bytes, dict[str, int]]:
    data = b"\x00"
    offs: dict[str, int] = {}
    for name in IMPORT_NAMES:
        offs[name] = len(data)
        data += name.encode() + b"\x00"
    return data, offs


def _build_dynsym(offs: dict[str, int]) -> bytes:
    def sym(no: int) -> bytes:
        return struct.pack("<IBBHQQ", no, 0x12, 0, 0, 0, 0)

    out = b"\x00" * 24
    for name in IMPORT_NAMES:
        out += sym(offs[name])
    return out


def _build_rela() -> bytes:
    out = b""
    for i in range(len(IMPORT_NAMES)):
        out += struct.pack("<QQq", _got_slot(i), ((i + 1) << 32) | 7, 0)  # R_X86_64_JUMP_SLOT
    return out


def _sh(name, sh_type, flags, addr, offset, size, link=0, info=0, align=16, entsize=0) -> bytes:
    return struct.pack("<IIQQQQIIQQ", name, sh_type, flags, addr, offset, size, link, info, align, entsize)


def make(out_path: str) -> None:
    text = _build_text()
    pltsec = _build_pltsec()
    got = b"\x00" * 32

    # 回填 3 处 call: 目标 = .plt.sec entry 起点(endbr64 处)
    for i, off in enumerate(CALL_OFFSETS):
        call_addr = TEXT_VADDR + off
        target = PLTSEC_VADDR + i * ENTRY
        text[off + 1: off + 5] = struct.pack("<i", target - (call_addr + 5))

    pltsec_off = _align(TEXT_OFFSET + len(text))
    got_off = _align(pltsec_off + len(pltsec))
    dynstr, offs = _build_dynstr()
    dynstr_off = _align(got_off + len(got), 8)
    dynsym_off = _align(dynstr_off + len(dynstr), 8)
    dynsym = _build_dynsym(offs)
    rela_off = _align(dynsym_off + len(dynsym), 8)
    rela = _build_rela()
    shstr_off = _align(rela_off + len(rela), 8)

    shstr = b"\x00.text\x00.plt.sec\x00.got.plt\x00.dynstr\x00.dynsym\x00.rela.plt\x00.shstrtab\x00"
    n_text, n_pltsec, n_got = 1, 7, 16
    n_dynstr, n_dynsym, n_rela, n_shstr = 25, 33, 41, 51
    shoff = _align(shstr_off + len(shstr), 8)

    e_ident = b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 8
    ehdr = e_ident + struct.pack(
        "<HHIQQQIHHHHHH", 3, 0x3E, 1, TEXT_VADDR, 0, shoff, 0, 64, 0, 0, 64, 8, 7,
    )

    shs = b"\x00" * 64
    shs += _sh(n_text, 1, 6, TEXT_VADDR, TEXT_OFFSET, len(text))
    shs += _sh(n_pltsec, 1, 6, PLTSEC_VADDR, pltsec_off, len(pltsec), entsize=ENTRY)   # .plt.sec
    shs += _sh(n_got, 1, 3, GOT_VADDR, got_off, len(got), align=8, entsize=8)
    shs += _sh(n_dynstr, 3, 2, 0, dynstr_off, len(dynstr), align=1)
    shs += _sh(n_dynsym, 11, 2, 0, dynsym_off, len(dynsym), link=4, info=1, align=8, entsize=24)
    shs += _sh(n_rela, 4, 2, 0, rela_off, len(rela), link=5, info=1, align=8, entsize=24)
    shs += _sh(n_shstr, 3, 0, 0, shstr_off, len(shstr), align=1)

    blob = bytearray(ehdr)
    blob += b"\x00" * (TEXT_OFFSET - len(blob))
    for block, off in (
        (text, TEXT_OFFSET), (pltsec, pltsec_off), (got, got_off),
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
    print(f"[OK] {out_path}  ({out.stat().st_size} bytes, .plt.sec 3×endbr64+ff25, call 跳 entry 起点)")


if __name__ == "__main__":
    import sys
    make(sys.argv[1] if len(sys.argv) > 1 else "cet-target.elf")
