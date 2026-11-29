"""生成 --detour 测试用 ELF: strncpy 有 GOT 槽位但**没有 PLT stub**.

对应现实场景: 用 -fno-plt 编译时, 部分导入函数只有 GOT 槽, 调用走
`call qword ptr [rip+got]`, 二进制里根本没有它的 PLT stub.
此时若要把某处 call 改指向它, 等长补丁无路可走, 必须注入 `jmp [rip+got]` 跳板.

与 make_test_elf.py 的差异:
  * .plt 只造 strcpy / scanf 两个 stub (strncpy 故意缺席)
  * .text 第三处 call 指向 scanf 的 stub (而非 strncpy)
  * .text 与 .plt 之间留 64 字节对齐空隙, 供注入 6 字节跳板

验证命令:
  python -m dilipa patch samples/detour-fno-plt.elf -r scanf:strncpy --detour --out /tmp/p.elf
"""
import struct
from pathlib import Path

TEXT_VADDR = 0x1000
PLT_VADDR = 0x1100
GOT_VADDR = 0x1200
TEXT_OFFSET = 0x40
GAP_AFTER_TEXT = 64          # 留给跳板注入的空间

CALL_OFFSETS = (0x0C, 0x15, 0x1E)
IMPORT_NAMES = ("strcpy", "scanf", "strncpy")   # 三个都有 GOT 槽
STUB_NAMES = ("strcpy", "scanf")                 # 但只有两个有 PLT stub


def _align(value: int, align: int = 16) -> int:
    return (value + align - 1) // align * align


def _build_text() -> bytearray:
    buf = bytearray()
    buf += b"\x55"
    buf += b"\x48\x89\xe5"
    buf += b"\x48\x83\xec\x40"
    for _ in CALL_OFFSETS:
        buf += b"\x48\x8d\x7d\xe0"
        buf += b"\xe8\x00\x00\x00\x00"
    buf += b"\x48\x83\xc4\x40"
    buf += b"\x5d"
    buf += b"\xc3"
    return buf


def _build_plt() -> bytes:
    stubs = bytearray()
    for i, _name in enumerate(STUB_NAMES):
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
        r_info = ((i + 1) << 32) | 7
        out += struct.pack("<QQq", r_offset, r_info, 0)
    return out


def _sh(name, sh_type, flags, addr, offset, size, link=0, info=0, align=16, entsize=0) -> bytes:
    return struct.pack("<IIQQQQIIQQ", name, sh_type, flags, addr, offset, size, link, info, align, entsize)


def make(out_path: str) -> None:
    text = _build_text()
    plt = _build_plt()
    got = b"\x00" * 32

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

    # 三处 call: 两处指向真实 stub, 第三处也指向 scanf (strncpy 无 stub 可指)
    targets = (0, 1, 1)
    for off, ti in zip(CALL_OFFSETS, targets):
        call_addr = TEXT_VADDR + off
        target = PLT_VADDR + ti * 16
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
    make(sys.argv[1] if len(sys.argv) > 1 else "detour-fno-plt.elf")
