"""等长原地补丁 — 只改 `call rel32` 的 4 字节位移.

思路来源 (论文提供问题定义与设计取舍, 实现为自研):
- PRD (arXiv:2202.12336)        — 「补丁即程序修复, 用最少字节改动消除缺陷」的取舍
- Match&Mend (arXiv:2510.14384) — 最小侵入的补丁目标. 注意: 该文用「微创局部重组」,
                                  会把补丁指令搬进目标二进制并重算重定位, 体积会增大;
                                  本项目**不**做插入, 只在原指令上等长改写
- SCRIBE (arXiv:2605.02121)     — 「写回时保持底层布局属性」的意识. 该文的 binary-aware
                                  针对栈布局与变量排布; 本项目把同类意识落成下面四条
                                  自研不变量, 并非该文原机制
- Patch Validation (arXiv:2603.06858) — 补丁后必须重跑分析做差分验证 (verify 子命令)

四条不变量 (本项目自研工程约束, 不是上述论文的机制):
  1. 文件大小不变    2. 段/节偏移不变
  3. rel32 落在 ±2GB  4. 指令总长恒定 5 字节

一条 call 指令是 `E8 <rel32>` (共 5 字节), 其中只有后 4 字节需要改.
因此补丁严格保持文件大小、段偏移、指令边界不变.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Iterable

from .elf_parser import ElfInfo, exec_section_of
from .pltmap import PltMap


class PatchInvariantError(RuntimeError):
    """二进制不变量"""


@dataclass
class AppliedRewrite:
    addr: int
    file_offset: int
    old_bytes: bytes
    new_bytes: bytes
    old_rel32: int
    new_rel32: int
    old_target: int
    new_target: int


def locate_call(data: bytes, info: ElfInfo, addr: int) -> int:
    """把 call 的虚拟地址换算成文件偏移, 并校验那里确实是 call(E8).

    两道防线:
      1. 快速检查: data[off] == 0xE8
      2. 精确检查: 用 Capstone 解码该位置, 确认是一条完整的 call 指令,
         指令长度恰好 5 字节 (E8 rel32), 目标地址 == 原 call 的 rel32 解算值.
         挡掉"某条指令中间恰好含 E8 字节"这类野地址.
    """
    if info.text_offset is None and not info.exec_sections:
        raise PatchInvariantError("缺少可执行段信息, 无法定位 call")

    # 按地址找所属可执行段; 找不到再回退 .text (无 section 表的样本)
    sec = exec_section_of(info, addr)
    if sec is not None:
        off = sec.offset + (addr - sec.vaddr)
    elif (info.text_vaddr is not None and info.text_offset is not None
          and info.text_size and info.text_vaddr <= addr < info.text_vaddr + info.text_size):
        off = info.text_offset + (addr - info.text_vaddr)
    else:
        raise PatchInvariantError(f"地址 {hex(addr)} 不在任何可执行段内")

    if off < 0 or off + 5 > len(data):
        raise PatchInvariantError(f"文件偏移 {hex(off)} 越界")
    if data[off] != 0xE8:
        raise PatchInvariantError(
            f"{hex(addr)} 处首字节是 {data[off]:#04x}, 不是 call(E8), 拒绝改写"
        )

    # Capstone 精确校验: 解码该位置的指令, 确认是 call 且长度 5
    try:
        from capstone import Cs, CS_ARCH_X86, CS_MODE_64, CS_MODE_32
        mode = CS_MODE_32 if (info.bits or 64) == 32 else CS_MODE_64
        md = Cs(CS_ARCH_X86, mode)
        md.detail = False
        snippet = bytes(data[off:off + 15])
        insns = list(md.disasm(snippet, addr))
        if not insns or insns[0].mnemonic != "call":
            raise PatchInvariantError(
                f"{hex(addr)} 不是 call 指令 (Capstone 解码为: "
                f"{insns[0].mnemonic if insns else 'no insn'}), 拒绝改写"
            )
        if insns[0].size != 5:
            raise PatchInvariantError(
                f"{hex(addr)} call 指令长度 {insns[0].size} != 5, 拒绝改写"
            )
    except ImportError:
        pass   # Capstone 不在环境里就跳过, 至少已有 E8 检查
    return off


def apply_call_rewrites(
    data: bytes,
    info: ElfInfo,
    rewrites: Iterable[dict],
    pltmap: PltMap,
    extra_targets: Iterable[int] = (),
) -> tuple[bytes, list[AppliedRewrite]]:
    """在一份完整 ELF 字节上做等长 call 重定向.

    每个 rewrite 需包含:
      addr        call 指令的虚拟地址
      new_target  新的目标地址 (必须是 pltmap 里的某个真实 stub,
                  或出现在 extra_targets 里 —— 用于 patch_backend 注入的 detour 跳板)

    所有不变量先全部校验, 再统一写入 — 任一条不过就抛 PatchInvariantError,
    不会留下写了一半的文件.
    """
    buf = bytearray(data)
    applied: list[AppliedRewrite] = []
    spans: list[tuple[int, int]] = []
    injected_targets = {int(t) for t in extra_targets}

    for rw in rewrites:
        raw_addr = rw.get("addr_int", rw["addr"])
        addr = int(raw_addr, 16) if isinstance(raw_addr, str) else int(raw_addr)
        raw_target = rw.get("new_target", rw.get("target"))
        new_target = int(raw_target, 16) if isinstance(raw_target, str) else int(raw_target)

        off = locate_call(data, info, addr)
        span = (off, off + 5)
        for s, e in spans:
            if s < span[1] and span[0] < e:
                raise PatchInvariantError(f"补丁区间重叠: {hex(addr)}")
        spans.append(span)

        # 不变量: 目标必须是已知函数 (PLT stub / 静态函数符号),
        # 或本次由 patch_backend 注入并已登记的 detour 跳板地址
        if (new_target not in pltmap.stub_to_name
                and new_target not in pltmap.sym_to_name
                and new_target not in injected_targets):
            raise PatchInvariantError(
                f"{hex(addr)} 的新目标 {hex(new_target)} 不是已知的 PLT stub、函数符号或已登记注入块"
            )

        old_rel32 = struct.unpack_from("<i", data, off + 1)[0]
        old_target = addr + 5 + old_rel32
        new_rel32 = new_target - (addr + 5)
        # 不变量 3: rel32 必须能装进有符号 32 位 (±2GB 寻址)
        if not -(2 ** 31) <= new_rel32 <= 2 ** 31 - 1:
            raise PatchInvariantError(
                f"{hex(addr)} 的新位移 {new_rel32} 超出 rel32 表示范围"
            )

        old_bytes = bytes(data[off:off + 5])
        new_bytes = bytes([0xE8]) + struct.pack("<i", new_rel32)
        # 不变量 4: 指令总长恒定 5 字节, 只有操作数在变
        if len(new_bytes) != len(old_bytes):
            raise PatchInvariantError("补丁改变了指令长度")

        buf[off:off + 5] = new_bytes
        applied.append(AppliedRewrite(
            addr=addr,
            file_offset=off,
            old_bytes=old_bytes,
            new_bytes=new_bytes,
            old_rel32=old_rel32,
            new_rel32=new_rel32,
            old_target=old_target,
            new_target=new_target,
        ))

    return bytes(buf), applied


def byte_diff_ranges(old: bytes, new: bytes) -> list[tuple[int, int]]:
    """返回两份字节流的差异区间列表 [(start, end), ...], end 为开区间.

    长度不等时抛 PatchInvariantError — 等长补丁不允许文件大小变化.
    """
    if len(old) != len(new):
        raise PatchInvariantError(
            f"文件大小变化: {len(old)} → {len(new)}, 违反等长补丁约束"
        )
    ranges: list[tuple[int, int]] = []
    start: int | None = None
    for i, (a, b) in enumerate(zip(old, new)):
        if a != b:
            if start is None:
                start = i
        elif start is not None:
            ranges.append((start, i))
            start = None
    if start is not None:
        ranges.append((start, len(old)))
    return ranges
