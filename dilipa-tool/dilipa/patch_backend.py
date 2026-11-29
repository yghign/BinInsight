"""ELF 已加载空隙(code cave)分配与 detour 写入 — 补丁的空间管理层.

算法来源(直接移植代码, 非按论文重写):
  Shellphish / angr 团队的 Patcherex, BSD-2-Clause (UC Regents, 两条款).
  上游文件: patcherex/backends/detourbackends/_elf.py
    - find_space()              → 本文件 PatchBackend.find_space()
    - setup_headers() 的 try_reuse_unused_space 分支
                                → 本文件 PatchBackend.alloc_code()
  上游: https://github.com/angr/patcherex
  许可: 移植说明见 dilipa-tool/NOTICE, 上游条款原文见 dilipa-tool/LICENSE.patcherex

相对上游的删减(这些是刻意不移植的):
  * 不依赖 angr / cle: 上游 maddress_to_baddress() 走
    project.loader.main_object.addr_to_offset(), 这里改用 PT_LOAD 程序头
    自行换算, 无程序头时回退到 SHF_ALLOC section.
  * 不依赖 compilerex / clang: 本模块只接受已汇编好的机器码 bytes.
  * 不移植段扩展与 PT_NOTE 替换: 空间不足时抛 InsufficientSpaceError,
    绝不靠扩大段来"硬塞"——那会改变文件大小, 破坏等长补丁不变量.
  * 新增无 PT_LOAD 回退分支: patcherex 只面向可加载的 Linux ELF,
    本项目的测试样本与部分固件镜像没有程序头, 需要按 section 间隙估算.

与 patcher.py 的分工:
  patcher.py       — 等长 call rel32 重定向, 目标必须是已有符号(不新增代码)
  patch_backend.py — 需要新增代码时, 先在已加载空隙里分配并写入, 返回其虚拟地址,
                     再交给 patcher.py 把 call 指过去 (即 detour)
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import IntFlag
from io import BytesIO
from pathlib import Path
from typing import Optional

from elftools.elf.constants import P_FLAGS, SH_FLAGS
from elftools.elf.elffile import ELFFile


class PatchBackendError(RuntimeError):
    """空间管理层通用错误."""


class InsufficientSpaceError(PatchBackendError):
    """已加载空隙不够 — 未移植段扩展, 必须显式失败."""


class AddressTranslationError(PatchBackendError):
    """虚拟地址无法换算成文件偏移."""


class Perm(IntFlag):
    """与 patcherex _elf.py 中的 Perm 保持一致."""

    UNDEF = 8
    R = 4
    W = 2
    E = 1
    RW = R | W
    RE = R | E
    RWE = R | W | E


@dataclass
class FreeSpace:
    """一段可用空隙. kind: loaded(已映射, 可注入) / file / memory."""

    kind: str
    file_start: Optional[int] = None
    file_size: Optional[int] = None
    mem_start: Optional[int] = None
    mem_size: Optional[int] = None
    perm: Perm = Perm.UNDEF

    def as_dict(self) -> dict:
        return {
            "kind": self.kind,
            "file_start": hex(self.file_start) if self.file_start is not None else None,
            "file_size": self.file_size,
            "mem_start": hex(self.mem_start) if self.mem_start is not None else None,
            "mem_size": self.mem_size,
            "perm": self.perm.name,
        }


@dataclass
class InjectedBlock:
    """一次注入的结果: 代码放在哪、占多少字节."""

    vaddr: int
    file_offset: int
    size: int


class PatchBackend:
    """在 ELF 的已加载空隙里分配并写入机器码."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.ocontent = self.path.read_bytes()
        self.ncontent = self.ocontent  # 工作副本, 未 save 前不落盘
        self.elf = ELFFile(BytesIO(self.ocontent))
        self.free_space: list[FreeSpace] = []
        self._allocations: list[FreeSpace] = []  # 已分配块: 位于 section 之外, 地址翻译要查它
        self.find_space()

    # ── 空隙发现 (移植自 patcherex find_space) ─────────────────────

    def find_space(self) -> list[FreeSpace]:
        """枚举 section 间 / segment 间的空隙, 只把已加载段内的标为 loaded."""
        self.free_space = []
        load_segments = [s for s in self.elf.iter_segments() if s["p_type"] == "PT_LOAD"]
        sorted_segments = sorted(load_segments, key=lambda x: x["p_offset"])
        alloc_sections = [s for s in self.elf.iter_sections() if s["sh_flags"] & SH_FLAGS.SHF_ALLOC]
        sorted_sections = sorted(alloc_sections, key=lambda x: (x["sh_offset"], x["sh_size"]))

        if not sorted_segments:
            # 无程序头(测试样本 / 部分固件): 按 section 间隙估算, 权限取自前一节
            self._find_space_by_sections(sorted_sections)
            return self.free_space

        # 1) section 之间的空隙, 必须落在同一个 PT_LOAD 内才算已加载
        for prev_sec, next_sec in zip(sorted_sections, sorted_sections[1:]):
            for segment in sorted_segments:
                if segment.section_in_segment(prev_sec) and segment.section_in_segment(next_sec):
                    if next_sec["sh_offset"] > (prev_sec["sh_offset"] + prev_sec["sh_size"]):
                        self.free_space.append(FreeSpace(
                            kind="loaded",
                            file_start=prev_sec["sh_offset"] + prev_sec["sh_size"],
                            file_size=next_sec["sh_offset"] - (prev_sec["sh_offset"] + prev_sec["sh_size"]),
                            mem_start=prev_sec["sh_addr"] + prev_sec["sh_size"],
                            mem_size=next_sec["sh_addr"] - (prev_sec["sh_addr"] + prev_sec["sh_size"]),
                            perm=Perm.RW if segment["p_flags"] & P_FLAGS.PF_W else Perm.RE,
                        ))

        # 2) segment 之间的空隙(未映射, 仅报告, 不用于注入)
        for prev, nxt in zip(sorted_segments, sorted_segments[1:]):
            if nxt["p_offset"] > (prev["p_offset"] + prev["p_filesz"]):
                self.free_space.append(FreeSpace(
                    kind="file",
                    file_start=prev["p_offset"] + prev["p_filesz"],
                    file_size=nxt["p_offset"] - (prev["p_offset"] + prev["p_filesz"]),
                ))
            if nxt["p_vaddr"] > (prev["p_vaddr"] + prev["p_memsz"]):
                self.free_space.append(FreeSpace(
                    kind="memory",
                    mem_start=prev["p_vaddr"] + prev["p_memsz"],
                    mem_size=nxt["p_vaddr"] - (prev["p_vaddr"] + prev["p_memsz"]),
                ))

        return self.free_space

    def _find_space_by_sections(self, sorted_sections) -> None:
        for prev_sec, next_sec in zip(sorted_sections, sorted_sections[1:]):
            file_gap = next_sec["sh_offset"] - (prev_sec["sh_offset"] + prev_sec["sh_size"])
            mem_gap = next_sec["sh_addr"] - (prev_sec["sh_addr"] + prev_sec["sh_size"])
            if file_gap <= 0 or mem_gap <= 0:
                continue
            flags = prev_sec["sh_flags"]
            if flags & SH_FLAGS.SHF_EXECINSTR:
                perm = Perm.RE
            elif flags & SH_FLAGS.SHF_WRITE:
                perm = Perm.RW
            else:
                perm = Perm.R
            self.free_space.append(FreeSpace(
                kind="loaded",
                file_start=prev_sec["sh_offset"] + prev_sec["sh_size"],
                file_size=file_gap,
                mem_start=prev_sec["sh_addr"] + prev_sec["sh_size"],
                mem_size=mem_gap,
                perm=perm,
            ))

    def loaded_spaces(self, perm: Optional[Perm] = None) -> list[FreeSpace]:
        """已加载空隙, 默认按文件大小降序(与 patcherex loaded_free_space 一致)."""
        spaces = [s for s in self.free_space if s.kind == "loaded"]
        if perm is not None:
            spaces = [s for s in spaces if s.perm == perm]
        return sorted(spaces, key=lambda s: -(s.file_size or 0))

    # ── 分配 (移植自 setup_headers 的 try_reuse_unused_space 分支) ──

    def alloc_code(self, size: int, align: int = 16) -> FreeSpace:
        """从最大的 RE 空隙里切 size 字节; 不够就抛 InsufficientSpaceError."""
        if size <= 0:
            raise PatchBackendError("分配大小必须为正数")
        for space in self.loaded_spaces(Perm.RE):
            if space.file_start is None or space.mem_start is None:
                continue
            start = (space.mem_start + align - 1) & ~(align - 1)
            pad = start - space.mem_start
            if (space.mem_size or 0) - pad < size or (space.file_size or 0) - pad < size:
                continue
            allocated = FreeSpace(
                kind="loaded",
                file_start=space.file_start + pad,
                file_size=size,
                mem_start=start,
                mem_size=size,
                perm=space.perm,
            )
            # 扣减剩余空隙, 与上游 reuse_code 的递减写法一致
            consumed = pad + size
            space.file_start += consumed
            space.file_size -= consumed
            space.mem_start += consumed
            space.mem_size -= consumed
            self._allocations.append(allocated)
            return allocated
        raise InsufficientSpaceError(
            f"没有能容纳 {size} 字节的已加载可执行空隙 (RE). "
            "本模块未移植段扩展, 不会为了腾空间改变文件大小."
        )

    # ── 地址换算 (替代上游对 cle 的依赖) ──────────────────────────

    def addr_to_offset(self, vaddr: int) -> int:
        for seg in self.elf.iter_segments():
            if seg["p_type"] != "PT_LOAD":
                continue
            if seg["p_vaddr"] <= vaddr < seg["p_vaddr"] + seg["p_filesz"]:
                return int(seg["p_offset"] + (vaddr - seg["p_vaddr"]))
        for sec in self.elf.iter_sections():
            if not sec["sh_flags"] & SH_FLAGS.SHF_ALLOC:
                continue
            if sec["sh_addr"] <= vaddr < sec["sh_addr"] + sec["sh_size"]:
                return int(sec["sh_offset"] + (vaddr - sec["sh_addr"]))
        # 回退: section 之间的已加载空隙(含本次分配的注入块).
        # 这些地址不属于任何 section, 上游靠 cle 的段映射覆盖, 这里显式登记.
        for space in [*self._allocations, *self.free_space]:
            if space.kind != "loaded" or space.mem_start is None or space.file_start is None:
                continue
            if space.mem_start <= vaddr < space.mem_start + (space.mem_size or 0):
                return int(space.file_start + (vaddr - space.mem_start))
        raise AddressTranslationError(f"虚拟地址 {hex(vaddr)} 不在任何已加载段/节内")

    def patch_bin(self, vaddr: int, content: bytes) -> int:
        """按虚拟地址覆盖写, 返回文件偏移. 越界直接报错, 不做静默截断."""
        off = self.addr_to_offset(vaddr)
        if off < 0 or off + len(content) > len(self.ncontent):
            raise PatchBackendError(f"写入越界: offset={hex(off)} size={len(content)}")
        self.ncontent = self.ncontent[:off] + content + self.ncontent[off + len(content):]
        return off

    def read_mem(self, vaddr: int, size: int) -> bytes:
        off = self.addr_to_offset(vaddr)
        return self.ncontent[off:off + size]

    # ── 注入 ─────────────────────────────────────────────────────

    def inject(self, code: bytes, align: int = 16) -> InjectedBlock:
        """在已加载可执行空隙里写入 code, 返回其虚拟地址(供 call 重定向使用)."""
        if not code:
            raise PatchBackendError("注入代码不能为空")
        space = self.alloc_code(len(code), align=align)
        off = self.patch_bin(space.mem_start, code)
        return InjectedBlock(vaddr=space.mem_start, file_offset=off, size=len(code))

    def save(self, path: Optional[str | Path] = None) -> Path:
        out = Path(path) if path else self.path
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(self.ncontent)
        return out
