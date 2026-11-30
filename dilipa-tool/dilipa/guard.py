"""--guard 补丁编排：给定 ELF + strcpy 调用点 + 容量，注入有界拷贝 wrapper 并把 call 指过去.

流程（每个 strcpy 调用点）：
  1. 定容量：--capacity 手动覆盖优先（source=manual），否则用静态分析结论
     （capacity_confident 且 stack_capacity 有值 → source=heuristic）；
  2. 容量拿不到（dst-not-stack / capacity-unknown / capacity-inconsistent）→
     **拒绝该点并记 reason**，不降级、不猜；
  3. 生成 wrapper（build_guard_wrapper 内含 capstone 自检）；
  4. 在已加载 RE 空隙里分配并写入（patch_backend；空间不足抛 InsufficientSpaceError，不扩段）；
  5. call strcpy@plt → call wrapper_vaddr（等长 5 字节 rel32 改写，extra_targets 登记注入块）。

绝不静默降级到 --replace：容量不可确认的点直接跳过并报告；空间不足直接失败。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .elf_parser import ElfInfo
from .patcher import apply_call_rewrites, AppliedRewrite
from .patch_backend import PatchBackend
from .pltmap import PltMap
from .wrapper import WrapperSpec, build_guard_wrapper

GUARD_WRAPPER_NAME = "__dilipa_guard_strcpy"


@dataclass
class GuardInjection:
    """一处成功注入的 wrapper 元数据（写进 patched.json 的 injections 字段）."""

    func_name: str
    capacity: int
    source: str          # 'heuristic' | 'manual'
    vaddr: int
    file_offset: int
    bytes_hex: str

    def as_dict(self) -> dict:
        return {
            "func_name": self.func_name,
            "capacity": self.capacity,
            "source": self.source,
            "vaddr": self.vaddr,
            "file_offset": self.file_offset,
            "bytes": self.bytes_hex,
        }


@dataclass
class GuardRejection:
    """一处因容量不可确认而拒绝的调用点."""

    address: int
    func: str
    reason: str

    def as_dict(self) -> dict:
        return {"address": hex(self.address), "func": self.func, "reason": self.reason}


@dataclass
class GuardResult:
    patched: bytes
    injections: list[GuardInjection] = field(default_factory=list)
    rejections: list[GuardRejection] = field(default_factory=list)
    rewrites: list[dict] = field(default_factory=list)
    applied: list[AppliedRewrite] = field(default_factory=list)


def apply_guard_patch(
    elf_path: str,
    info: ElfInfo,
    callsites,
    pltmap: PltMap,
    manual_caps: dict[int, int],
) -> GuardResult:
    """注入 wrapper 并改写 call，返回待写出的字节与注入/拒绝清单.

    只处理 target_func == 'strcpy' 的调用点（批 0 唯一模板）。
    InsufficientSpaceError 会向上抛（cli 负责报错退出，不降级）。
    """
    backend = PatchBackend(elf_path)
    injections: list[GuardInjection] = []
    rejections: list[GuardRejection] = []
    rewrites: list[dict] = []
    extra_targets: list[int] = []

    for cs in callsites:
        if cs.target_func != "strcpy":
            continue

        # 1) 定容量
        if cs.address in manual_caps:
            cap = manual_caps[cs.address]
            source = "manual"
        elif cs.capacity_confident and cs.stack_capacity:
            cap = cs.stack_capacity
            source = "heuristic"
        else:
            rejections.append(GuardRejection(
                address=cs.address,
                func=cs.target_func,
                reason=cs.capacity_reason or "capacity-unknown",
            ))
            continue

        # 2) 生成 wrapper（含 capstone 自检；写错即抛 WrapperError）
        spec = WrapperSpec(func="strcpy", capacity=cap)
        code = build_guard_wrapper(spec)

        # 3) 分配并写入（空间不足 → InsufficientSpaceError 上抛，不扩段不改大小）
        space = backend.alloc_code(len(code), align=16)
        vaddr = int(space.mem_start or 0)
        file_off = backend.patch_bin(vaddr, code)

        injections.append(GuardInjection(
            func_name=GUARD_WRAPPER_NAME,
            capacity=cap,
            source=source,
            vaddr=vaddr,
            file_offset=file_off,
            bytes_hex=code.hex(),
        ))
        extra_targets.append(vaddr)

        # 4) 待改写清单：call strcpy@plt → call wrapper
        rewrites.append({
            "type": "guard_inject",
            "addr": hex(cs.address),
            "addr_int": cs.address,
            "old": cs.target_plt,
            "old_func": cs.target_func,
            "old_target": cs.target_addr,
            "new_func": GUARD_WRAPPER_NAME,
            "new_target": vaddr,
            "capacity": cap,
        })

    # 5) 等长改写 call（注入块地址通过 extra_targets 登记）
    patched, applied = apply_call_rewrites(
        backend.ncontent, info, rewrites, pltmap, extra_targets=extra_targets
    )
    return GuardResult(patched=patched, injections=injections, rejections=rejections,
                       rewrites=rewrites, applied=applied)
