"""Dilipa CLI — 子命令: analyze / scan-dir / lift / patch / verify / space / audit / prove / gui.

用法:
  dilipa analyze target.elf                   # 扫描危险调用 (--format json|sarif|text)
  dilipa scan-dir fw_root/                    # 递归扫描固件目录下所有 ELF, 汇总
  dilipa lift    target.elf --func main       # 反汇编指定函数, 生成 JSON
  dilipa patch   target.elf --replace strcpy:strncpy --out patched.elf
  dilipa verify  target.elf patched.elf        # 差分验证补丁
  dilipa space   target.elf                    # 列出可注入代码的已加载空隙

Windows 下如果直接执行 dilipa 找不到命令:
  python -m dilipa analyze target.elf         # 用 python -m 代替
"""
from __future__ import annotations
import json
import os
import struct
import sys
from pathlib import Path

import click

from . import __version__
from .elf_parser import parse_elf, ElfInfo, ExecSection, exec_section_of
from .disassembler import disassemble, call_sites_to_dicts, UnsupportedArchError
from .danger_funcs import DANGER_NAMES, safe_replace, cwe_of
from .pltmap import build_plt_map
from .patcher import apply_call_rewrites, locate_call, byte_diff_ranges, PatchInvariantError
from .patch_backend import (
    PatchBackend,
    PatchBackendError,
    InsufficientSpaceError,
    Perm,
)
from .guard import apply_guard_patch
from .wrapper import WrapperError, WrapperSpec, verify_wrapper_encoding, capacity_from_wrapper, CAPACITY_IMM_OFFSET
from .sarif import to_sarif
from .report import render_html, summarize

# x86-64 的 `jmp qword ptr [rip+disp32]` 共 6 字节, 与 PLT stub 同形
JMP_RIP_SIZE = 6


# ── Windows 编码修复 ────────────────────────────────────────────
# Windows CMD 默认 GBK (cp936), Python 输出 UTF-8 会乱码.
# 尝试把 stdout/stderr 重配置为 UTF-8, 并把控制台切到 65001 代码页.
def _fix_windows_encoding() -> None:
    if sys.platform != "win32":
        return
    # 1) 切代码页 (chcp 65001) — 让 cmd 认识 UTF-8 输出
    try:
        import ctypes
        ctypes.windll.kernel32.SetConsoleOutputCP(65001)
        ctypes.windll.kernel32.SetConsoleCP(65001)
    except Exception:
        pass  # 忽略: 在重定向 / 非控制台环境会失败

    # 2) 重配置 Python 的 stdout/stderr 为 UTF-8
    #    reconfigure 是 TextIOBase 的方法，但 pyright 的 TextIO stub 里没声明
    #    — 用 getattr 绕过去保证类型安全
    try:
        reconf = getattr(sys.stdout, "reconfigure", None)
        if reconf is not None:
            reconf(encoding="utf-8", errors="replace")
    except Exception:
        pass
    try:
        reconf = getattr(sys.stderr, "reconfigure", None)
        if reconf is not None:
            reconf(encoding="utf-8", errors="replace")
    except Exception:
        pass


_fix_windows_encoding()


def _header(elf: ElfInfo) -> dict:
    return {
        "tool": "dilipa",
        "version": __version__,
        "path": elf.path,
        "arch": elf.arch,
        "bits": elf.bits,
        "endian": elf.endian,
        "e_type": elf.e_type,
        "entry": hex(elf.entry),
        "sections": elf.sections,
    }


@click.group(help="Dilipa — 二进制微补丁工具集")
@click.version_option(__version__)
def main() -> None:
    pass


# ── analyze ──────────────────────────────────────────────────

def _scan_segments(info: ElfInfo, elf: str) -> list[ExecSection]:
    """返回要扫描的可执行段; 无 section header 时回退到 .text.

    正常 ELF 走 info.exec_sections (含 .init/.fini/.text.unlikely 等);
    极少数被裁剪掉 section 表但保留 .text 信息的样本, 回退旧路径.
    """
    if info.exec_sections:
        return info.exec_sections
    if info.text_offset is not None and info.text_vaddr is not None and info.text_size:
        return [ExecSection(
            name=".text",
            offset=info.text_offset,
            vaddr=info.text_vaddr,
            size=info.text_size,
            data=_read_text_section(elf, info),
        )]
    return []


def _scan_one(elf: str, with_instructions: bool = False) -> dict:
    """扫描单个 ELF, 返回报告 dict (供 analyze 与 scan-dir 复用).

    覆盖**全部可执行段** (SHF_EXECINSTR), 不再只扫 .text —— .init / .fini /
    .text.unlikely / .text.hot 里的危险调用同样会被发现.
    每个危险调用带 section 与 file_offset (SARIF 需要文件内字节偏移).

    with_instructions=True 时额外在 report["_instructions"] 放指令流
    (带 section 字段) —— 供 GUI 渲染反汇编视图, 不写入 JSON 报告.
    """
    info = parse_elf(elf)
    segments = _scan_segments(info, elf)
    if not segments:
        raise RuntimeError("未找到可执行段, 无法反汇编")

    pltmap = build_plt_map(elf)
    all_sites = []
    instruction_count = 0
    scanned_sections: list[str] = []
    instructions: list[dict] = []
    for seg in segments:
        res = disassemble(seg.data, seg.vaddr, info.arch, info.bits,
                          pltmap=pltmap, endian=info.endian)
        all_sites.extend(res.call_sites)
        instruction_count += len(res.instructions)
        scanned_sections.append(seg.name)
        if with_instructions:
            for ins in res.instructions:
                item = dict(ins)
                item["section"] = seg.name
                instructions.append(item)

    report = _header(info)
    report["cmd"] = "analyze"
    report["scanned_sections"] = scanned_sections
    report["plt"] = {
        "resolved": len(pltmap.name_to_stub),
        "names": pltmap.available_names(),
        "static_func_symbols": len(pltmap.sym_to_name),
        "got_slots": len(pltmap.name_to_got),
        "resolver": pltmap.source,
    }
    calls = call_sites_to_dicts(all_sites)
    # 补 section + file_offset: 虚拟地址 → 所属可执行段内的文件偏移
    for c in calls:
        try:
            addr = int(c["address"], 16)
        except (ValueError, TypeError):
            c["section"] = None
            c["file_offset"] = None
            continue
        sec = exec_section_of(info, addr)
        c["section"] = sec.name if sec else None
        c["file_offset"] = (sec.offset + (addr - sec.vaddr)) if sec else None
    report["calls"] = calls
    report["dangerous"] = [c for c in calls if c["is_dangerous"]]
    report["stack_risks"] = [c for c in calls if c["risk_level"] != "none"]
    report["instruction_count"] = instruction_count
    if with_instructions:
        report["_instructions"] = instructions
    return report


def _emit_report(report: dict, output: str, fmt: str, quiet: bool = False) -> None:
    """按格式写出单份扫描报告."""
    if fmt == "sarif":
        doc = to_sarif([report], __version__)
        with open(output, "w", encoding="utf-8") as f:
            json.dump(doc, f, indent=2, ensure_ascii=False)
    elif fmt == "html":
        with open(output, "w", encoding="utf-8") as f:
            f.write(render_html([report], __version__))
    elif fmt == "json":
        rep = dict(report)
        rep.pop("_instructions", None)
        rep["summary"] = summarize(rep)
        with open(output, "w", encoding="utf-8") as f:
            json.dump(rep, f, indent=2, ensure_ascii=False)
    else:  # text: 只打印, 不写文件
        return

    if not quiet:
        click.echo(f"[✓] 分析完成: {output}")


def _print_report(report: dict) -> None:
    """控制台摘要 (各格式共用)."""
    plt = report["plt"]
    click.echo(f"    PLT 解析: {plt['resolved']} 个符号"
               f" (resolver: {plt['resolver']}, GOT 槽 {plt['got_slots']} 个)")
    click.echo(f"    指令总数: {report['instruction_count']}")
    click.echo(f"    call 总数: {len(report['calls'])}")
    click.echo(f"    危险调用: {len(report['dangerous'])}")
    click.echo(f"    栈风险:   {len(report['stack_risks'])}")
    for d in report["dangerous"]:
        cap = f", 栈容量={d['stack_capacity']}" if d["stack_capacity"] else ""
        click.echo(
            f"      - {d['target_func']} @ {d['address']} ({d['cwe']})"
            f" 风险={d['risk_level']}{cap}  → {d['safe_alt']}"
        )


@main.command(help="扫描 ELF 文件中的危险函数调用, 输出报告 (json / sarif / text)")
@click.argument("elf", type=click.Path(exists=True))
@click.option(
    "--output", "-o",
    type=click.Path(),
    default=None,
    help="输出路径 (默认 dilipa-report.json / .sarif; text 格式不写文件)",
)
@click.option(
    "--format", "fmt",
    type=click.Choice(["json", "sarif", "html", "text"]),
    default="json",
    help="输出格式: json(默认) / sarif(CI) / html(可视化报告) / text(仅终端)",
)
def analyze(elf: str, output: str | None, fmt: str) -> None:
    # PE 文件走独立命令, 避免 pyelftools 抛出难以理解的解析错误
    try:
        with open(elf, "rb") as f:
            magic = f.read(2)
    except OSError as e:
        click.echo(f"[!] 无法读取文件: {e}", err=True)
        sys.exit(1)
    if magic == b"MZ":
        click.echo("[!] 这是 PE (Windows) 文件, 请用 `dilipa scan-pe <file>`", err=True)
        sys.exit(1)

    try:
        report = _scan_one(elf)
    except UnsupportedArchError as e:
        click.echo(f"[!] {e}", err=True)
        sys.exit(1)
    except RuntimeError as e:
        click.echo(f"[!] {e}", err=True)
        sys.exit(1)

    ext = {"json": "json", "sarif": "sarif", "html": "html", "text": ""}[fmt]
    if output is None:
        output = f"dilipa-report.{ext}" if ext else ""

    click.echo(f"[*] {Path(elf).name}  {report['arch']}/{report['bits']}位")
    _print_report(report)
    if output:
        _emit_report(report, output, fmt)


# ── scan-dir ────────────────────────────────────────────────

_ELF_MAGIC = b"\x7fELF"


def _is_elf_file(path: Path) -> bool:
    """按 magic 识别 ELF —— 固件解包目录里混着脚本/压缩包/配置, 不能靠后缀."""
    try:
        with path.open("rb") as f:
            return f.read(4) == _ELF_MAGIC
    except OSError:
        return False


@main.command("scan-dir", help="递归扫描目录下所有 ELF, 汇总危险调用 (固件解包目录)")
@click.argument("directory", type=click.Path(exists=True, file_okay=False))
@click.option("--output", "-o", type=click.Path(), default=None,
              help="汇总输出路径 (默认 dilipa-dir-report.json / .sarif / .html; text 不写文件)")
@click.option("--format", "fmt", type=click.Choice(["text", "json", "sarif", "html"]),
              default="text", help="输出格式: text(默认) / json / sarif / html")
@click.option("--cwe", "cwe_filter", default=None,
              help="只统计指定 CWE, 如 CWE-120")
def scan_dir(directory: str, output: str | None, fmt: str, cwe_filter: str | None) -> None:
    root = Path(directory)
    reports: list[dict] = []
    failed: list[tuple[str, str]] = []
    non_elf = 0

    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        if not _is_elf_file(p):
            non_elf += 1
            continue
        try:
            reports.append(_scan_one(str(p)))
        except UnsupportedArchError as e:
            failed.append((str(p), str(e)))
        except Exception as e:          # 单个文件解析失败不能中断整目录
            failed.append((str(p), f"{type(e).__name__}: {e}"))

    findings: list[tuple[str, dict]] = []
    for rep in reports:
        for d in rep["dangerous"]:
            if cwe_filter and d.get("cwe") != cwe_filter:
                continue
            findings.append((rep["path"], d))

    by_cwe: dict[str, int] = {}
    by_func: dict[str, int] = {}
    for _path, d in findings:
        cwe = d.get("cwe") or "unknown"
        by_cwe[cwe] = by_cwe.get(cwe, 0) + 1
        by_func[d["target_func"]] = by_func.get(d["target_func"], 0) + 1

    summary = {
        "tool": "dilipa",
        "version": __version__,
        "cmd": "scan-dir",
        "root": str(root),
        "cwe_filter": cwe_filter,
        "elf_scanned": len(reports),
        "non_elf_skipped": non_elf,
        "elf_failed": len(failed),
        "total_dangerous": len(findings),
        "by_cwe": dict(sorted(by_cwe.items(), key=lambda kv: -kv[1])),
        "by_func": dict(sorted(by_func.items(), key=lambda kv: -kv[1])),
        "findings": [
            {"path": p, "address": d["address"], "func": d["target_func"],
             "cwe": d.get("cwe"), "risk": d.get("risk_level")}
            for p, d in findings
        ],
        "failed": [{"path": p, "error": e} for p, e in failed],
    }

    click.echo(f"[*] 扫描目录: {root}")
    click.echo(f"    ELF 文件: {len(reports)}  非 ELF 跳过: {non_elf}  解析失败: {len(failed)}")
    click.echo(f"    危险调用: {len(findings)}" + (f" (仅 {cwe_filter})" if cwe_filter else ""))
    if by_cwe:
        click.echo("    按 CWE 分布:")
        for cwe, n in summary["by_cwe"].items():
            click.echo(f"      {cwe:10s} {n}")
    for p, d in findings[:20]:
        click.echo(f"      {Path(p).name}: {d['target_func']} @ {d['address']}"
                   f" ({d.get('cwe')}) 风险={d.get('risk_level')}")
    if len(findings) > 20:
        click.echo(f"      ... 还有 {len(findings) - 20} 条, 详见报告")
    for p, e in failed[:5]:
        click.echo(f"    [!] {Path(p).name}: {e}", err=True)

    if fmt == "text":
        return
    if output is None:
        ext = {"json": "json", "sarif": "sarif", "html": "html"}[fmt]
        output = f"dilipa-dir-report.{ext}"

    # --cwe 过滤同样作用于 sarif / html (只保留命中的 findings)
    src = reports
    if cwe_filter:
        src = []
        for r in reports:
            r2 = dict(r)
            r2["dangerous"] = [d for d in r["dangerous"] if d.get("cwe") == cwe_filter]
            src.append(r2)

    if fmt == "sarif":
        doc = to_sarif(src, __version__)
        with open(output, "w", encoding="utf-8") as f:
            json.dump(doc, f, indent=2, ensure_ascii=False)
    elif fmt == "html":
        with open(output, "w", encoding="utf-8") as f:
            f.write(render_html(src, __version__))
    else:
        with open(output, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2, ensure_ascii=False)
    click.echo(f"[✓] 汇总报告: {output}")
    if fmt == "html":
        click.echo("    提示: HTML 可直接用浏览器打开或打印")


# ── scan-pe ─────────────────────────────────────────────────

@main.command("scan-pe", help="扫描 PE (Windows exe/dll) 的危险导入调用 (最小原型)")
@click.argument("pe", type=click.Path(exists=True))
@click.option("--output", "-o", type=click.Path(), default=None,
              help="输出路径 (默认 dilipa-pe-report.json / .sarif; text 不写文件)")
@click.option("--format", "fmt", type=click.Choice(["text", "json", "sarif", "html"]),
              default="text", help="输出格式: text(默认) / json / sarif / html")
def scan_pe_cmd(pe: str, output: str | None, fmt: str) -> None:
    from .pe_scan import scan_pe
    from .pe_parser import PeFormatError

    try:
        report = scan_pe(pe)
    except PeFormatError as e:
        click.echo(f"[!] PE 解析失败: {e}", err=True)
        sys.exit(1)
    except ValueError as e:
        click.echo(f"[!] {e}", err=True)
        sys.exit(1)

    click.echo(f"[*] {Path(pe).name}  {report['arch']}/{report['bits']}位  "
               f"导入 {report['import_count']} 个函数 / {len(report['import_dlls'])} 个 DLL")
    click.echo(f"    扫描段: {', '.join(report['scanned_sections']) or '(无可执行段)'}")
    click.echo(f"    指令总数: {report['instruction_count']}")
    click.echo(f"    导入调用: {len(report['calls'])}   危险: {len(report['dangerous'])}")
    for d in report["dangerous"]:
        click.echo(f"      - {d['target_func']} @ {d['address']}"
                   f" ({d['cwe']}) → {d['safe_alt']}")

    if fmt == "text":
        return
    if output is None:
        ext = {"json": "json", "sarif": "sarif", "html": "html"}[fmt]
        output = f"dilipa-pe-report.{ext}"
    _emit_report(report, output, fmt)
    if fmt == "html":
        click.echo("    提示: HTML 可直接用浏览器打开或打印")


# ── lift ─────────────────────────────────────────────────────

@main.command(help="反汇编 .text 段, 生成 ast-diff.json (供网页工作台读取)")
@click.argument("elf", type=click.Path(exists=True))
@click.option(
    "--output", "-o",
    type=click.Path(),
    default="ast-diff.json",
    help="JSON 输出路径 (默认 ast-diff.json)",
)
@click.option(
    "--func", "-f",
    default=None,
    help="只列出该函数内的 call (按符号名匹配, 需要有符号表)",
)
def lift(elf: str, output: str, func: str | None) -> None:
    info = parse_elf(elf)

    if info.text_offset is None:
        click.echo("[!] 未找到 .text 段", err=True)
        sys.exit(1)

    code = _read_text_section(elf, info)
    pltmap = build_plt_map(elf)
    try:
        result = disassemble(code, info.text_vaddr or 0, info.arch, info.bits, pltmap=pltmap, endian=info.endian)
    except UnsupportedArchError as e:
        click.echo(f"[!] {e}", err=True)
        sys.exit(1)

    ast_diff = _header(info)
    ast_diff["cmd"] = "lift"
    ast_diff["source"] = "dilipa lift"
    ast_diff["plt"] = {"resolved": len(pltmap.name_to_stub), "names": pltmap.available_names()}
    ast_diff["instructions"] = result.instructions

    # 伪 C: 这里简化 — 我们根据 call 生成伪 C 片段, 用于网页工作台展示
    ast_diff["pseudo_c"] = _make_pseudo_c(result.call_sites, info)

    # 修改建议 (替换 call 目标)
    changes: list[dict] = []
    for cs in result.call_sites:
        if cs.is_dangerous and cs.safe_alt:
            changes.append({
                "type": "replace_call",
                "addr": hex(cs.address),
                "old": cs.target_plt,
                "old_func": cs.target_func,
                "new_target_func": cs.safe_alt,
                "cwe": cs.cwe,
                "safe_suggestion": _suggest_fix(cs.target_func, cs.safe_alt),
            })

    ast_diff["changes"] = changes

    with open(output, "w", encoding="utf-8") as f:
        json.dump(ast_diff, f, indent=2, ensure_ascii=False)

    click.echo(f"[✓] 反汇编完成: {output}")
    click.echo(f"    反汇编指令: {len(result.instructions)}")
    click.echo(f"    call 指令:  {len(result.call_sites)}")
    click.echo(f"    修改建议:   {len(changes)}")


# ── patch ─────────────────────────────────────────────────────

@main.command(help="等长改写 call rel32, 输出 patched 二进制 + patched.json")
@click.argument("elf", type=click.Path(exists=True))
@click.option(
    "--replace", "-r",
    multiple=True,
    default=None,
    help="替换项, 格式 old_func:new_func, 可多次指定. 例: strcpy:strncpy",
)
@click.option(
    "--out", "-o",
    type=click.Path(),
    default="patched.elf",
    help="patched 二进制输出路径 (默认 patched.elf)",
)
@click.option(
    "--dry-run",
    is_flag=True,
    help="只预览不写盘",
)
@click.option(
    "--detour",
    is_flag=True,
    help="替代函数无现成 PLT stub 时, 在已加载空隙注入 jmp [rip+GOT] 跳板",
)
@click.option(
    "--guard",
    is_flag=True,
    help="注入有界拷贝 wrapper, 按栈缓冲区容量截断 strcpy 的超长输入 (容量不可确认即拒绝, 不降级) (实验性: 需 ≥43 字节已加载可执行空隙, 真实二进制多不满足)",
)
@click.option(
    "--capacity",
    multiple=True,
    default=None,
    help="手动覆盖某 strcpy 调用点的容量, 形如 0x100f=64 (地址按十六进制, 容量可十进制或 0xNN)", 
)
def patch(
    elf: str,
    replace: tuple[tuple[str, ...], ...],
    out: str,
    dry_run: bool,
    detour: bool,
    guard: bool,
    capacity: tuple[str, ...],
) -> None:
    """把 call 的 rel32 重定向到安全函数的 PLT stub.

    等长原地改写: 只改 4 字节操作数, 文件大小 / 段布局 / 指令边界全部不变.
    算法对应 PRD / Match&Mend / SCRIBE 的 "复用已有 PLT stub, 不注入新代码".

    --detour: 目标函数没有 PLT stub (如 -fno-plt 编译)、但 GOT 里有槽位时,
    在已加载可执行空隙里写一条 `jmp qword ptr [rip+disp32]` 跳板再把 call
    指过去. 跳板只读 GOT, 不复制被调函数代码, 文件总大小仍不变.
    空间分配算法移植自 Patcherex (BSD-2), 见 patch_backend.py.
    """
    if not replace and not guard:
        click.echo("[!] 至少要指定一个 --replace old:new, 或加 --guard", err=True)
        sys.exit(1)

    info = parse_elf(elf)
    if info.text_offset is None:
        click.echo("[!] 未找到 .text 段", err=True)
        sys.exit(1)

    pltmap = build_plt_map(elf)
    code = _read_text_section(elf, info)
    try:
        result = disassemble(code, info.text_vaddr or 0, info.arch, info.bits, pltmap=pltmap, endian=info.endian)
    except UnsupportedArchError as e:
        click.echo(f"[!] {e}", err=True)
        sys.exit(1)

    # --guard: 注入有界拷贝 wrapper. 独立路径，优先于 --replace；失败显式报错、不降级。
    if guard:
        _do_guard_patch(elf, info, result, pltmap, out, dry_run, capacity)
        return

    click.echo(
        "[!] --replace 只改 call 目标, 不补长度检查; strncpy 等替代的第三参数取自栈上残留值, "
        "不保证安全. 要真正按容量拦截超长输入, 请用 --guard.",
        err=True,
    )

    repl_map: dict[str, str] = {}
    for pair in replace:
        # pair 是一个 tuple, 其中包含冒号分隔的字符串
        s = pair[0] if isinstance(pair, tuple) else pair
        if ":" in s:
            old, new = s.split(":", 1)
            repl_map[old.strip()] = new.strip()

    # 替代函数必须本来就被程序导入(动态)或定义(静态), 否则没有可指向的地址.
    # --detour 时放宽: 只要 GOT 里有槽位, 就能造一条 jmp [rip+got] 跳板跳过去.
    missing = [new for new in repl_map.values() if pltmap.lookup_target(new) is None]
    if missing and not detour:
        click.echo(f"[!] 替代函数没有可指向的地址: {', '.join(missing)}", err=True)
        candidates = sorted(set(pltmap.available_names()) | set(pltmap.sym_to_name.values()))
        click.echo(f"    该程序可用符号: {', '.join(candidates) or '(无)'}", err=True)
        click.echo("    等长补丁不能指向未导入/未定义的函数 (否则需要新增代码, 违反不变量).", err=True)
        if any(pltmap.lookup_got(n) is not None for n in missing):
            have_got = [n for n in missing if pltmap.lookup_got(n) is not None]
            click.echo(
                f"    其中 {', '.join(have_got)} 有 GOT 槽位, 加 --detour 可注入跳板再试.", err=True
            )
        sys.exit(1)
    if missing:
        no_got = [n for n in missing if pltmap.lookup_got(n) is None]
        if no_got:
            click.echo(
                f"[!] --detour 也无法处理: {', '.join(no_got)} 既无 PLT stub 也无 GOT 槽位",
                err=True,
            )
            click.echo("    跳板形态是 jmp qword ptr [rip+disp32], 必须存在可读的 GOT 槽.", err=True)
            sys.exit(1)

    changes: list[dict] = []
    for cs in result.call_sites:
        if cs.target_func in repl_map:
            new_func = repl_map[cs.target_func]
            changes.append({
                "type": "replace_call",
                "addr": hex(cs.address),
                "addr_int": cs.address,
                "old": cs.target_plt,
                "old_func": cs.target_func,
                "old_target": cs.target_addr,
                "new_func": new_func,
                "new_target": pltmap.lookup_target(new_func),
                "cwe": cs.cwe,
            })

    if not changes:
        click.echo("[i] 没有找到可替换的 call 指令")
        return

    # ── --detour: 为没有 PLT stub 的目标注入跳板, 再把 call 指过去 ──
    base_bytes = Path(elf).read_bytes()
    detour_blocks: dict[str, dict] = {}
    if missing:
        try:
            backend = PatchBackend(elf)
        except PatchBackendError as e:
            click.echo(f"[!] detour 初始化失败: {e}", err=True)
            sys.exit(1)

        for name in missing:
            got_addr = pltmap.lookup_got(name)
            if got_addr is None:
                continue  # 上面已挡过, 这里只做类型收窄
            try:
                space = backend.alloc_code(JMP_RIP_SIZE, align=16)
            except InsufficientSpaceError as e:
                click.echo(f"[!] 注入 {name} 的跳板失败: {e}", err=True)
                click.echo("    该文件没有足够的已加载可执行空隙, --detour 不扩段.", err=True)
                sys.exit(1)

            stub_vaddr = int(space.mem_start or 0)
            disp = got_addr - (stub_vaddr + JMP_RIP_SIZE)
            if not -(2 ** 31) <= disp <= 2 ** 31 - 1:
                click.echo(
                    f"[!] {name}: GOT 槽 {hex(got_addr)} 距跳板 {hex(stub_vaddr)} "
                    "超出 rel32 的 ±2GB 寻址范围",
                    err=True,
                )
                sys.exit(1)

            stub_code = b"\xff\x25" + struct.pack("<i", disp)
            backend.patch_bin(stub_vaddr, stub_code)
            detour_blocks[name] = {
                "func": name,
                "vaddr": stub_vaddr,
                "file_offset": int(space.file_start or 0),
                "bytes": stub_code.hex(),
                "got": got_addr,
            }
            click.echo(
                f"[*] 注入跳板: {name} @ {hex(stub_vaddr)}"
                f" → jmp qword ptr [{hex(got_addr)}]  ({JMP_RIP_SIZE} 字节, 落在已加载 RE 空隙)"
            )

        base_bytes = backend.ncontent
        for c in changes:
            if c["new_target"] is None and c["new_func"] in detour_blocks:
                c["new_target"] = detour_blocks[c["new_func"]]["vaddr"]

    click.echo(f"[*] 将要替换 {len(changes)} 处 call (等长改写 4 字节 rel32):")
    for c in changes:
        target_txt = hex(c["new_target"]) if c["new_target"] is not None else "未解析"
        click.echo(
            f"    {c['addr']}: {c['old_func']} → {c['new_func']}"
            f"  (目标 {target_txt}, {c['cwe'] or 'safety'})"
        )

    if dry_run:
        click.echo("[dry-run] 不写盘, 结束")
        return

    try:
        patched, applied = apply_call_rewrites(
            base_bytes,
            info,
            changes,
            pltmap,
            extra_targets=[b["vaddr"] for b in detour_blocks.values()],
        )
    except PatchInvariantError as e:
        click.echo(f"[!] 补丁中止, 未写盘: {e}", err=True)
        sys.exit(1)

    out_path = Path(out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(patched)

    out_json = out_path.with_suffix(".json")
    report = _header(info)
    report["cmd"] = "patch"
    report["output"] = str(out_path)
    report["strategy"] = (
        "detour_inject_jmp_stub" if detour_blocks else "equal_length_call_rel32_rewrite"
    )
    report["changes"] = changes
    if detour_blocks:
        report["detours"] = list(detour_blocks.values())
    report["applied"] = [
        {
            "addr": hex(a.addr),
            "file_offset": hex(a.file_offset),
            "old_bytes": a.old_bytes.hex(),
            "new_bytes": a.new_bytes.hex(),
            "old_rel32": a.old_rel32,
            "new_rel32": a.new_rel32,
            "old_target": hex(a.old_target),
            "new_target": hex(a.new_target),
        }
        for a in applied
    ]

    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)

    click.echo(f"[✓] 已写出补丁二进制: {out_path}")
    click.echo(f"[✓] 变更记录 JSON: {out_json}")
    click.echo("    下一步: dilipa verify 原文件 补丁文件  (差分验证)")


# ── space ─────────────────────────────────────────────────────

@main.command(help="列出可注入代码的已加载空隙 (算法移植自 Patcherex find_space, BSD-2)")
@click.argument("elf", type=click.Path(exists=True))
@click.option(
    "--output", "-o",
    type=click.Path(),
    default=None,
    help="可选: 把空隙清单写成 JSON",
)
def space(elf: str, output: str | None) -> None:
    """枚举 section/segment 间隙, 标出哪些位于已加载段内、能否放可执行代码.

    这是 detour 类补丁的前置步骤: 先知道哪里有空间, 才能决定能否注入跳板.
    空间不足时本工具不会扩展段 (那会破坏等长补丁不变量).
    """
    try:
        backend = PatchBackend(elf)
    except PatchBackendError as e:
        click.echo(f"[!] {e}", err=True)
        sys.exit(1)

    loaded = backend.loaded_spaces()
    re_spaces = backend.loaded_spaces(Perm.RE)
    total_re = sum(s.file_size or 0 for s in re_spaces)

    click.echo(f"[*] {Path(elf).name}: 已加载空隙 {len(loaded)} 处, 其中可执行(RE) {len(re_spaces)} 处")
    if not loaded:
        click.echo("    没有发现 section 间的已加载空隙 (各节紧密排列)")
    for s in loaded[:20]:
        click.echo(
            f"    {s.perm.name:<4} vaddr={hex(s.mem_start or 0)} "
            f"file={hex(s.file_start or 0)} size={s.file_size} 字节"
        )
    if len(loaded) > 20:
        click.echo(f"    ... 其余 {len(loaded) - 20} 处省略")
    click.echo(f"[*] 可注入代码总量: {total_re} 字节"
               + (f", 最大单段 {re_spaces[0].file_size} 字节" if re_spaces else ""))

    if output:
        report = _header(parse_elf(elf))
        report["cmd"] = "space"
        report["loaded_spaces"] = [s.as_dict() for s in loaded]
        report["injectable_bytes"] = total_re
        with open(output, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2, ensure_ascii=False)
        click.echo(f"[✓] 空隙清单: {output}")


# ── audit ────────────────────────────────────────────────────

@main.command(help="加固体检（只读）：PIE/NX/RELRO/Canary + FORTIFY 覆盖；不写二进制、不写盘")
@click.argument("elf", type=click.Path(exists=True))
@click.option(
    "--output", "-o",
    type=click.Path(),
    default=None,
    help="可选：把体检报告写成 JSON",
)
def audit(elf: str, output: str | None) -> None:
    """只读评估: 基础加固 + 危险函数的 FORTIFY 覆盖（裸 vs *_chk）. 与 --guard/--replace 不同, 本命令不产出补丁."""
    from .audit import audit as run_audit

    try:
        rep = run_audit(elf)
    except Exception as e:  # noqa: BLE001
        click.echo(f"[!] audit 失败: {e}", err=True)
        sys.exit(1)

    h = rep["hardening"]
    f = rep["fortify"]

    def _yn(ok) -> str:
        if ok is None: return "? 未知"
        return "✓ 是" if ok else "✗ 否"

    click.echo(f"[*] {Path(elf).name}   架构 {rep['arch']}/{rep['bits']}位")
    click.echo("── 基础加固 ──")
    click.echo(f"    PIE     {_yn(h['pie'])}")
    click.echo(f"    NX      {_yn(h['nx'])}")
    click.echo(f"    RELRO   {'✓ ' + h['relro'] if h['relro'] != 'none' else '✗ none'}")
    click.echo(f"    Canary  {_yn(h['canary'])}")

    click.echo("── FORTIFY 覆盖 ──")
    if not f["enabled"]:
        click.echo("    未启用（符号里没有任何 *_chk）")
    if not f["functions"]:
        click.echo("    （未发现这些危险函数的调用）")
    else:
        click.echo(f"    {'裸函数':<9}{'加固版':<16}{'裸':>4}{'加固':>5}{'覆盖率':>8}")
        for bare, st in f["functions"].items():
            cov = "-" if st["coverage"] is None else f"{st['coverage'] * 100:.0f}%"
            click.echo(f"    {bare:<9}{st['checked_name']:<16}{st['bare']:>4}{st['checked']:>5}{cov:>8}")
            if st["bare_addresses"]:
                click.echo(f"        裸调用地址: {', '.join(st['bare_addresses'])}")

    click.echo("── 结论 ──")
    click.echo(f"    {rep['conclusion']}")

    if output:
        with open(output, "w", encoding="utf-8") as fjson:
            json.dump(rep, fjson, indent=2, ensure_ascii=False)
        click.echo(f"[✓] 体检报告: {output}")


# ── verify ───────────────────────────────────────────────────

@main.command(help="差分验证补丁: 指令数不变 / 字节差异只出现在 call 操作数 / 危险调用按改写数下降")
@click.argument("original", type=click.Path(exists=True))
@click.argument("patched", type=click.Path(exists=True))
@click.option(
    "--output", "-o",
    type=click.Path(),
    default="verify-report.json",
    help="JSON 输出路径 (默认 verify-report.json)",
)
def verify(original: str, patched: str, output: str) -> None:
    """Patch Validation (2026) 风格的后置检查.

    对应论文的主张: 补丁是否成立不能靠"看起来对", 必须重新分析补丁后的二进制.
    """
    info_o = parse_elf(original)
    info_p = parse_elf(patched)
    pm_o = build_plt_map(original)
    pm_p = build_plt_map(patched)

    # --detour 注入的跳板既不在 PLT 也不在符号表里. 若不登记, 补丁后的
    # `call <跳板地址>` 会被当成未知目标, 差分验证就会误判成"没改过".
    # 跳板清单从 patch 子命令写出的同名 JSON 里读 (与 patched.elf 同目录).
    detours: list[dict] = []
    injections: list[dict] = []
    injection_record_missing = False
    detour_json = Path(patched).with_suffix(".json")
    if detour_json.exists():
        try:
            payload = json.loads(detour_json.read_text(encoding="utf-8"))
            detours = list(payload.get("detours") or [])
            injections = list(payload.get("injections") or [])
        except (OSError, ValueError):
            detours = []
            injections = []
            injection_record_missing = True
    else:
        injection_record_missing = True
    if injection_record_missing:
        # 找不到注入记录时，wrapper 三项断言会对空列表空真 PASS —— 极危险。
        # 不能因缺 json 直接 FAIL（--replace 等无注入记录的正常用法会误伤），
        # 但必须在 stderr 明确告警，并在报告里标记 injection_record_missing。
        click.echo(
            f"[!] 未找到可读的 {detour_json.name}，注入记录无法登记"
            "（若该补丁未使用 --guard/--detour，可忽略；若用了，请带上同名 json 再验证）",
            err=True,
        )
    for blk in detours:
        try:
            vaddr = int(blk["vaddr"])
            func = str(blk["func"])
        except (KeyError, TypeError, ValueError):
            continue
        pm_p.stub_to_name[vaddr] = func
        pm_p.name_to_stub.setdefault(func, vaddr)
    # --guard 注入的 wrapper 块同理需要登记：否则补丁后的 `call <wrapper地址>` 解析不出名字，
    # diff/dangerous_calls 两项都会误判。
    for blk in injections:
        try:
            vaddr = int(blk["vaddr"])
            func = str(blk["func_name"])
        except (KeyError, TypeError, ValueError):
            continue
        pm_p.stub_to_name[vaddr] = func
        pm_p.name_to_stub.setdefault(func, vaddr)

    code_o = _read_text_section(original, info_o)
    code_p = _read_text_section(patched, info_p)
    try:
        res_o = disassemble(code_o, info_o.text_vaddr or 0, info_o.arch, info_o.bits, pltmap=pm_o, endian=info_o.endian)
        res_p = disassemble(code_p, info_p.text_vaddr or 0, info_p.arch, info_p.bits, pltmap=pm_p, endian=info_p.endian)
    except UnsupportedArchError as e:
        click.echo(f"[!] {e}", err=True)
        sys.exit(1)

    checks: list[dict] = []

    def add(name: str, passed: bool, detail: str) -> None:
        checks.append({"check": name, "passed": passed, "detail": detail})

    # 1) 文件大小不变
    size_o = Path(original).stat().st_size
    size_p = Path(patched).stat().st_size
    add("file_size_unchanged", size_o == size_p, f"{size_o} → {size_p}")

    # 2) 指令数与指令边界不变
    add(
        "instruction_count_unchanged",
        len(res_o.instructions) == len(res_p.instructions),
        f"{len(res_o.instructions)} → {len(res_p.instructions)}",
    )
    sizes_o = [i["size"] for i in res_o.instructions]
    sizes_p = [i["size"] for i in res_p.instructions]
    add("instruction_lengths_unchanged", sizes_o == sizes_p, "逐条 size 比对")

    # 3) 字节差异只能出现在 call 的 4 字节操作数里
    data_o = Path(original).read_bytes()
    data_p = Path(patched).read_bytes()
    diff = byte_diff_ranges(data_o, data_p)

    calls_o = {cs.address: cs for cs in res_o.call_sites}
    changed_calls = []
    for addr, cs in calls_o.items():
        other = next((x for x in res_p.call_sites if x.address == addr), None)
        if other is None:
            continue
        if cs.target_func != other.target_func:
            changed_calls.append((addr, cs, other))

    allowed_offsets: set[int] = set()
    if info_o.text_offset is not None and info_o.text_vaddr is not None:
        for addr, _, _ in changed_calls:
            off = info_o.text_offset + (addr - info_o.text_vaddr)
            allowed_offsets.update(range(off + 1, off + 5))
    # 注入的跳板本身是新增字节, 其占用区间也是允许的差异区
    for blk in detours:
        try:
            off = int(blk["file_offset"])
            size = len(bytes.fromhex(str(blk["bytes"])))
        except (KeyError, TypeError, ValueError):
            continue
        allowed_offsets.update(range(off, off + size))
    # --guard 注入的 wrapper 块同理: 原本是空隙(0x00), 注入后变机器码, 差异合法
    for blk in injections:
        try:
            off = int(blk["file_offset"])
            size = len(bytes.fromhex(str(blk["bytes"])))
        except (KeyError, TypeError, ValueError):
            continue
        allowed_offsets.update(range(off, off + size))

    outside = [r for r in diff if any(i not in allowed_offsets for i in range(*r))]
    add(
        "diff_limited_to_call_operand",
        not outside,
        f"差异区间 {len(diff)} 个, 越界 {len(outside)} 个",
    )

    # 4) 危险调用: 被改写的必须变安全, 危险总数必须按改写数下降
    danger_o = [c for c in res_o.call_sites if c.is_dangerous]
    danger_p = [c for c in res_p.call_sites if c.is_dangerous]

    still_dangerous = [n for _, _, n in changed_calls if n.target_func in DANGER_NAMES]
    add(
        "changed_calls_now_safe",
        not still_dangerous,
        f"{len(changed_calls)} 处改写, {len(still_dangerous)} 处仍危险",
    )
    add(
        "dangerous_calls_reduced",
        len(danger_p) == len(danger_o) - len(changed_calls),
        f"{len(danger_o)} → {len(danger_p)}, 改写 {len(changed_calls)} 处",
    )
    if danger_o:
        add(
            "patch_changed_something",
            bool(changed_calls),
            "原文件存在危险调用, 补丁必须至少改写一处",
        )

    # 5) --guard 注入块的三项断言（无注入时三项空过 → --replace/--detour 零回归）
    exec_ranges: list[tuple[int, int]] = []
    try:
        from elftools.elf.elffile import ELFFile as _ELFFile
        from elftools.elf.constants import SH_FLAGS as _SH_FLAGS
        with open(patched, "rb") as _f:
            _e = _ELFFile(_f)
            for _seg in _e.iter_segments():
                if _seg["p_type"] == "PT_LOAD" and (_seg["p_flags"] & 1):   # PF_X
                    _va = int(_seg["p_vaddr"])
                    exec_ranges.append((_va, _va + int(_seg["p_filesz"])))
            if not exec_ranges:
                # 无程序头（测试 fixture / 固件）：按 SHF_ALLOC section 估算可执行区间。
                # 注入块通常落在「可执行节」之后的空隙里，需把该空隙也视作可执行。
                _alloc = [s for s in _e.iter_sections() if s["sh_flags"] & _SH_FLAGS.SHF_ALLOC]
                _sorted = sorted(_alloc, key=lambda s: (int(s["sh_addr"]), int(s["sh_size"])))
                for _prev, _nxt in zip(_sorted, _sorted[1:]):
                    if _prev["sh_flags"] & _SH_FLAGS.SHF_EXECINSTR:
                        _s = int(_prev["sh_addr"]) + int(_prev["sh_size"])
                        _t = int(_nxt["sh_addr"])
                        if _t > _s:
                            exec_ranges.append((_s, _t))       # 可执行节之后的空隙
                for _s in _alloc:
                    if _s["sh_flags"] & _SH_FLAGS.SHF_EXECINSTR and int(_s["sh_size"]) > 0:
                        exec_ranges.append((int(_s["sh_addr"]), int(_s["sh_addr"]) + int(_s["sh_size"])))
    except Exception:
        exec_ranges = []

    inj_ok_space = inj_ok_decode = inj_ok_cap = True
    space_detail: list[str] = []
    decode_detail: list[str] = []
    cap_detail: list[str] = []
    for blk in injections:
        try:
            vaddr = int(blk["vaddr"])
            fo = int(blk["file_offset"])
            cap = int(blk["capacity"])
            raw = bytes.fromhex(str(blk["bytes"]))
        except (KeyError, TypeError, ValueError):
            inj_ok_space = inj_ok_decode = inj_ok_cap = False
            space_detail.append("注入块字段缺失")
            continue
        n = len(raw)
        wbytes = bytes(data_p[fo:fo + n])   # 从补丁后文件读，验证对文件的篡改

        in_exec = any(s <= vaddr and vaddr + n <= e for s, e in exec_ranges)
        bytes_match = (wbytes == raw)
        if not (in_exec and bytes_match and n > 0):
            inj_ok_space = False
            space_detail.append(f"{hex(vaddr)} exec={in_exec} bytes_match={bytes_match}")

        try:
            verify_wrapper_encoding(wbytes, WrapperSpec(func="strcpy", capacity=cap))
        except WrapperError as _e:
            inj_ok_decode = False
            decode_detail.append(f"{hex(vaddr)}: {_e}")

        imm = capacity_from_wrapper(wbytes)
        if imm != cap:
            inj_ok_cap = False
            cap_detail.append(f"{hex(vaddr)}: imm={imm} vs capacity={cap}")

    add("wrapper_injected_in_exec_space", inj_ok_space,
        f"{len(injections)} 注入块; " + ("; ".join(space_detail) or "均落在已加载可执行段且字节一致"))
    add("wrapper_decodes_as_expected", inj_ok_decode,
        f"{len(injections)} 注入块; " + ("; ".join(decode_detail) or "反汇编序列与模板逐条一致"))
    add("wrapper_capacity_matches", inj_ok_cap,
        f"{len(injections)} 注入块; " + ("; ".join(cap_detail) or "mov ecx,imm 与报告容量一致"))

    passed = all(c["passed"] for c in checks)
    report = {
        **_header(info_p),
        "cmd": "verify",
        "original": str(original),
        "patched": str(patched),
        "passed": passed,
        "injection_record_missing": injection_record_missing,
        "changed_calls": [
            {
                "addr": hex(a),
                "old_func": o.target_func,
                "new_func": n.target_func,
            }
            for a, o, n in changed_calls
        ],
        "byte_diff_ranges": [[hex(s), hex(e)] for s, e in diff],
        "detours": detours,
        "injections": injections,
        "checks": checks,
    }

    with open(output, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)

    click.echo(f"[{'✓' if passed else '✗'}] 验证结果: {'PASS' if passed else 'FAIL'}")
    for c in checks:
        mark = "✓" if c["passed"] else "✗"
        click.echo(f"    [{mark}] {c['check']}: {c['detail']}")
    click.echo(f"    变更 call: {len(changed_calls)} 处, 差异区间: {len(diff)} 个")
    click.echo(f"[✓] 验证报告: {output}")
    if injection_record_missing:
        click.echo(
            f"[!] 提示: 未找到 {detour_json.name}，注入记录无法登记，wrapper 三项断言未实际校验"
            "（见上方 stderr 警告；若该补丁用了 --guard/--detour，请带上同名 json 再验证）"
        )

    if not passed:
        sys.exit(1)


# ── 内部辅助 ──────────────────────────────────────────────────

def _read_text_section(elf_path: str, info: ElfInfo) -> bytes:
    from elftools.elf.elffile import ELFFile
    with open(elf_path, "rb") as f:
        elf = ELFFile(f)
        sec = elf.get_section_by_name(".text")
        if sec is None:
            raise RuntimeError(".text section not found")
        data = sec.data()
        if data is None:
            raise RuntimeError(".text section has no data")
        return data


def _make_pseudo_c(call_sites, info: ElfInfo) -> str:
    """简化伪 C — 把 call 转成 C 调用语句."""
    lines = ["// Dilipa 自动生成的伪 C 片段（简化版）"]
    lines.append(f"// 文件: {Path(info.path).name}  arch={info.arch}")
    lines.append("")
    lines.append("void lifted_function() {")
    lines.append("    // 以下是 .text 段中的所有外部函数调用")
    for cs in call_sites:
        mark = "  [危险]" if cs.is_dangerous else "       "
        hint = f"  ← 危险, 建议替换为 {cs.safe_alt}()" if cs.safe_alt else ""
        lines.append(f"    {mark} {cs.target_func}(&x);    // addr={hex(cs.address)}{hint}")
    lines.append("}")
    return "\n".join(lines)


def _suggest_fix(old: str, new: str) -> str:
    """给一行中文建议."""
    fixes = {
        ("strcpy", "strncpy"):
            "strncpy(buf, input, size-1); buf[size-1] = '\\0';",
        ("strcat", "strncat"):
            "strncat(dst, src, dst_size - strlen(dst) - 1);",
        ("gets", "fgets"):
            "fgets(buf, sizeof(buf), stdin); buf[strcspn(buf, '\\n')] = 0;",
        ("sprintf", "snprintf"):
            "snprintf(buf, sizeof(buf), fmt, ...);",
        ("scanf", "scanf_s"):
            "改用 scanf_s 或手动限制字段宽度 (scanf(\"%19s\", buf))",
    }
    return fixes.get((old, new), f"建议使用 {new}() 替代 {old}()")


# ── --guard 辅助 ───────────────────────────────────────────────

def _parse_capacities(items: tuple[str, ...]) -> dict[int, int]:
    """把 --capacity 的 'addr=cap' 列表解析成 {addr_int: cap_int}。地址按十六进制。"""
    manual: dict[int, int] = {}
    for item in items or ():
        if "=" not in item:
            click.echo(f"[!] --capacity 格式应为 addr=cap，收到 {item!r}", err=True)
            sys.exit(1)
        a, c = item.split("=", 1)
        try:
            a2 = a[2:] if a.lower().startswith("0x") else a
            addr = int(a2, 16)
            cap = int(c, 0)
        except ValueError:
            click.echo(f"[!] 无法解析 --capacity {item!r}", err=True)
            sys.exit(1)
        if cap < 1:
            click.echo(f"[!] capacity 必须 ≥1：{item!r}", err=True)
            sys.exit(1)
        manual[addr] = cap
    return manual


def _do_guard_patch(
    elf: str,
    info: ElfInfo,
    result,
    pltmap,
    out: str,
    dry_run: bool,
    capacity_items: tuple[str, ...],
) -> None:
    """执行 --guard：注入有界拷贝 wrapper 并改写 call；失败显式报错不降级。"""
    manual = _parse_capacities(capacity_items)
    try:
        gr = apply_guard_patch(elf, info, result.call_sites, pltmap, manual)
    except WrapperError as e:
        click.echo(f"[!] wrapper 生成自检失败: {e}", err=True)
        sys.exit(1)
    except InsufficientSpaceError as e:
        click.echo(f"[!] --guard 注入失败: {e}", err=True)
        click.echo("    该文件没有足够的已加载可执行空隙；--guard 不扩段、不改文件大小。", err=True)
        click.echo("    提示: 先跑 `dilipa space` 看可用空隙；容量确认后也可用 --capacity 指定。", err=True)
        sys.exit(1)

    for r in gr.rejections:
        click.echo(f"[i] 拒绝 {r.func} @ {hex(r.address)}: 容量不可确认 ({r.reason})", err=True)
    if not gr.injections:
        click.echo("[!] 没有可注入的 strcpy 调用点（容量均不可确认，或文件里没有 strcpy）", err=True)
        sys.exit(1)

    click.echo(f"[*] 将注入 {len(gr.injections)} 个有界拷贝 wrapper（等长改写 call rel32）:")
    for inj, rw in zip(gr.injections, gr.rewrites):
        nb = len(bytes.fromhex(inj.bytes_hex))
        click.echo(
            f"    {rw['addr']}: strcpy → {inj.func_name}  容量={inj.capacity}({inj.source})"
            f"  wrapper @ {hex(inj.vaddr)} ({nb} 字节, 已 capstone 自检)"
        )

    if dry_run:
        click.echo("[dry-run] 不写盘, 结束")
        return

    out_path = Path(out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(gr.patched)

    out_json = out_path.with_suffix(".json")
    report = _header(info)
    report["cmd"] = "patch"
    report["output"] = str(out_path)
    report["strategy"] = "guard_inject_bounded_copy"
    report["injections"] = [i.as_dict() for i in gr.injections]
    report["rejections"] = [r.as_dict() for r in gr.rejections]
    report["changes"] = gr.rewrites
    report["applied"] = [
        {
            "addr": hex(a.addr),
            "file_offset": hex(a.file_offset),
            "old_bytes": a.old_bytes.hex(),
            "new_bytes": a.new_bytes.hex(),
            "old_target": hex(a.old_target),
            "new_target": hex(a.new_target),
        }
        for a in gr.applied
    ]
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)

    click.echo(f"[✓] 已写出补丁二进制: {out_path}")
    click.echo(f"[✓] 变更记录 JSON: {out_json}")
    click.echo("    下一步: dilipa verify 原文件 补丁文件  (差分验证, 含 wrapper 三项断言)")


# ── prove ────────────────────────────────────────────────────

def _load_callsites(elf: str):
    info = parse_elf(elf)
    pltmap = build_plt_map(elf)
    code = _read_text_section(elf, info)
    result = disassemble(code, info.text_vaddr or 0, info.arch, info.bits,
                         pltmap=pltmap, endian=info.endian)
    return info, pltmap, result


def _parse_addr(text: str) -> int:
    t = text.strip().lower()
    return int(t[2:] if t.startswith("0x") else t, 16)


def _enclosing_func(elf_path: str, addr: int, call_targets=()) -> int | None:
    """推断 addr 所在函数的起点.

    优先级:
      1. STT_FUNC 符号且 st_size 覆盖 addr —— 精确;
      2. .eh_frame 的 FDE 区间覆盖 addr —— 编译器为每个函数留下的展开信息,
         strip 掉符号也仍在, 是真实二进制最可靠的范围来源;
      3. 地址 ≤ addr 的 call 目标中最大的一个 —— 仅对直接调用形态有效
         (-fno-plt 全是间接调用, 这一层会落空);
      4. 都没有 → None, 由调用方要求显式 --entry.
    """
    from elftools.elf.elffile import ELFFile
    best_exact = None
    with open(elf_path, "rb") as f:
        elf = ELFFile(f)
        for sec_name in (".symtab", ".dynsym"):
            sec = elf.get_section_by_name(sec_name)
            if sec is None:
                continue
            for sym in sec.iter_symbols():  # type: ignore[attr-defined]
                if sym["st_info"]["type"] != "STT_FUNC":
                    continue
                value = int(sym["st_value"])
                size = int(sym["st_size"])
                if value and size and value <= addr < value + size:
                    best_exact = value if best_exact is None else min(best_exact, value)
        if best_exact is not None:
            return best_exact

        try:
            for fde in elf.get_dwarf_info().EH_CFI_entries():
                try:
                    loc = int(fde.header["initial_location"])
                    rng = int(fde.header["address_range"])
                except Exception:
                    continue
                if rng and loc <= addr < loc + rng:
                    best_exact = loc if best_exact is None else min(best_exact, loc)
        except Exception:
            pass                     # 无 .eh_frame 或解析失败 —— 继续往下退化
        if best_exact is not None:
            return best_exact

    floor = [t for t in call_targets if t and t <= addr]
    return max(floor) if floor else None


def _build_static_only_report(info: ElfInfo, func_name: str, cs) -> dict:
    """非 x86-64 架构的 prove 结论: 明确标「仅静态」, 不伪造动态验证结果.

    Unicorn 模拟器只实现了 x86-64; 对 ARM/MIPS/i386 等架构, prove 不能给出
    vulnerable/safe 这种「已执行」的结论. 与其抛 inconclusive 让人误以为
    「跑了但没结果」, 不如显式声明 static_only=True + dynamic_supported=False.
    """
    report = _header(info)
    report["cmd"] = "prove"
    report["function"] = func_name
    report["call_site"] = hex(cs.address) if cs is not None else None
    report["capacity"] = cs.stack_capacity if cs is not None else None
    report["dynamic_supported"] = False
    report["static_only"] = True
    report["verdict"] = "inconclusive"
    report["reason"] = f"unsupported-arch:{info.arch}"
    report["note"] = ("prove 的动态验证基于 Unicorn x86-64; 该架构仅能做静态扫描, "
                      "请使用 dilipa analyze / scan-dir")
    return report


@main.command(help="动态验证: 以受控输入执行目标函数, 看返回地址是否被覆盖; --against 对照补丁后 ELF")
@click.argument("elf", type=click.Path(exists=True))
@click.option("--func", "func_name", default="strcpy", show_default=True, help="危险函数名")
@click.option("--at", "call_addr", default=None, help="call 指令地址(hex), 默认自动选第一处 --func 调用")
@click.option("--entry", "entry", default=None,
              help="执行起点(hex); 默认取调用点所在函数(符号→.eh_frame FDE→call 目标推断), 兜底 ELF 入口")
@click.option("--input", "input_text", default=None, help="注入的源字符串内容(默认 'A'*2*capacity)")
@click.option("--input-len", "input_len", type=int, default=None, help="注入 'A'*N")
@click.option("--input-hex", "input_hex", default=None, help="注入 hex 字节串, 例如 '414141253130246c78256e' (优先于 --input/--input-len)")
@click.option("--input-reg", "input_reg", default="rsi", show_default=True,
              help="payload 注入到哪个寄存器 (rsi=strcpy/src, rdx=snprintf/printf format)")
@click.option("--capacity", type=int, default=None, help="缓冲区容量, 默认取静态分析结果")
@click.option("--against", "patched_elf", default=None, type=click.Path(exists=True),
              help="对照补丁后 ELF, 用于给出「漏洞真实 → 补丁阻断」的结论")
@click.option("--max-insns", "max_insns", type=int, default=200000, show_default=True)
@click.option("--assume-noop", is_flag=True,
              help="未知导入函数按「返回 0」放行(近似模式, 结论会标记 approximated)")
@click.option("--libc", "libc_path", default=None, type=click.Path(exists=True),
              help="装载真实 libc (推荐 musl 的 libc.musl-x86_64.so.1); 给了就跑真库代码, 不再用内置语义")
@click.option("--init-libc", "init_libc", is_flag=True,
              help="尝试用 __libc_start_main 完成 libc 初始化(TLS/stdio/init_array); 失败会自动退回最小初始化")
@click.option("--dump-stack", is_flag=True,
              help="在 callsite 前 dump 栈内容 (调试格式化串漏洞, 输出每个 slot 值 + 敏感区域命中)")
@click.option("--force-intercept", is_flag=True,
              help="强制在 callsite 用内置语义替换目标函数调用(即使有 --libc)")
@click.option("--output", "-o", type=click.Path(), default=None, help="JSON 输出路径")
def prove(elf: str, func_name: str, call_addr: str | None, entry: str | None,
          input_text: str | None, input_len: int | None, input_hex: str | None,
          input_reg: str,
          capacity: int | None,
          patched_elf: str | None, max_insns: int, assume_noop: bool,
          libc_path: str | None, init_libc: bool, dump_stack: bool,
          force_intercept: bool,
          output: str | None) -> None:
    """把一个静态判断变成可观测证据.

    判定只看一件事: 保存的返回地址 [rbp+8] 有没有被写坏. 写坏了 → vulnerable,
    正常跑到哨兵 → safe, 没跑到危险调用就停了 → inconclusive.
    """
    # unicorn 只在 prove 里需要, 按需导入: 没装也不影响其余子命令
    try:
        from .emulate import ElfEmulator, EmulationError
    except ImportError:
        click.echo("[!] prove 需要 unicorn: pip install unicorn", err=True)
        sys.exit(1)

    try:
        info, pltmap, result = _load_callsites(elf)
    except UnsupportedArchError as e:
        click.echo(f"[!] {e}", err=True)
        sys.exit(1)

    # A4: 非 x86-64 —— 明确标「仅静态」, 不伪造动态验证结论.
    # 静态扫描对 ARM/MIPS/i386 仍然有效, 所以先尝试定位调用点再降级.
    if info.arch != "x86-64":
        cs = None
        try:
            if call_addr:
                a = _parse_addr(call_addr)
                cs = next((c for c in result.call_sites if c.address == a), None)
            else:
                cs = next((c for c in result.call_sites if c.target_func == func_name), None)
        except Exception:            # noqa: BLE001 — 地址解析失败不影响降级结论
            cs = None

        rep = _build_static_only_report(info, func_name, cs)
        if output:
            with open(output, "w", encoding="utf-8") as f:
                json.dump(rep, f, indent=2, ensure_ascii=False)

        click.echo(f"[i] {info.arch} 架构: prove 的动态验证仅支持 x86-64, 跳过执行")
        if cs is not None:
            cap_txt = f", 容量={cs.stack_capacity}" if cs.stack_capacity else ""
            click.echo(f"    静态扫描命中: {cs.target_func} @ {hex(cs.address)}"
                       f" ({cs.cwe}{cap_txt})")
        else:
            click.echo(f"    静态扫描未找到 {func_name} 调用点")
        click.echo("    该文件仍可用 `dilipa analyze` / `dilipa scan-dir` 做静态检测")
        click.echo("[?] 结论: inconclusive — 该架构不支持动态验证 (仅静态)")
        if output:
            click.echo(f"[✓] 报告: {output}")
        sys.exit(2)

    if info.e_type != "executable" and entry is None:
        # PIE 已支持: 装载时统一加 load bias, 这里只提示入口是相对偏移
        click.echo(f"[i] {info.e_type}: 地址按相对偏移处理, 装载时自动加 load bias; "
                   "入口默认取调用点所在函数(可用 --entry 覆盖)")

    if call_addr:
        addr = _parse_addr(call_addr)
        cs = next((c for c in result.call_sites if c.address == addr), None)
        if cs is None:
            click.echo(f"[!] {call_addr} 处没有 call 指令", err=True)
            sys.exit(1)
    else:
        cs = next((c for c in result.call_sites if c.target_func == func_name), None)
        if cs is None:
            click.echo(f"[!] 找不到 {func_name} 调用点; 先跑 analyze 看看解析结果", err=True)
            sys.exit(1)

    cap = capacity if capacity is not None else cs.stack_capacity
    if input_hex is not None:
        try:
            payload = bytes.fromhex(input_hex.strip())
        except ValueError as e:
            click.echo(f"[!] --input-hex 解析失败: {e}", err=True)
            sys.exit(1)
    elif input_text is not None:
        payload = input_text.encode("utf-8", "replace")
    else:
        n = input_len if input_len is not None else ((cap * 2) if cap else 64)
        payload = b"A" * max(1, n)

    if entry:
        start = _parse_addr(entry)
    else:
        targets = [c.target_addr for c in result.call_sites if c.target_addr]
        start = _enclosing_func(elf, cs.address, targets)
        if start is None:
            start = info.entry
            click.echo("[i] 未能定位调用点所在函数(无符号/FDE/调用目标), 退回 ELF 入口; "
                       "若判 inconclusive 请用 --entry 指定函数起始地址")
        elif start == info.entry:
            click.echo("[i] 未找到更近的函数起点, 使用 ELF 入口; 若判 inconclusive 请用 --entry")

    def _run(path: str, intercept):
        emu = ElfEmulator(path, payload, capacity=cap, max_insns=max_insns,
                          assume_noop=assume_noop, libc_path=libc_path,
                          init_libc=init_libc, dump_stack=dump_stack)
        return emu.run(start, cs.address, func_name, intercept=intercept, input_reg=input_reg)

    try:
        # force_intercept 强制 callsite 用内置语义替换（格式化串漏洞验证场景）
        orig_intercept = True if force_intercept else None
        orig = _run(elf, orig_intercept)
    except EmulationError as e:
        click.echo(f"[!] 无法建立执行镜像: {e}", err=True)
        sys.exit(1)

    patched = None
    if patched_elf:
        try:
            # 补丁后 call 已指向注入的 wrapper, 由 Unicorn 原样执行, 不再替换语义
            patched = _run(patched_elf, intercept=False)
        except EmulationError as e:
            click.echo(f"[!] 补丁后镜像无法执行: {e}", err=True)
            sys.exit(1)

    report = _header(info)
    report["cmd"] = "prove"
    report["function"] = func_name
    report["call_site"] = hex(cs.address)
    report["entry"] = hex(start)
    report["capacity"] = cap
    report["original"] = orig.as_dict()
    if patched is not None:
        report["patched"] = patched.as_dict()
        report["fixed"] = orig.verdict == "vulnerable" and patched.verdict == "safe"
    if output:
        with open(output, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2, ensure_ascii=False)

    icon = {"vulnerable": "[✗]", "safe": "[✓]", "inconclusive": "[?]"}

    def _line(tag: str, r) -> None:
        click.echo(f"{icon.get(r.verdict, '[?]')} {tag}: {r.verdict} — {r.reason}")
        approx = (f" [近似: {', '.join(r.assumed_imports)}]"
                  if getattr(r, "approximated", False) else "")
        click.echo(f"      返回地址槽 {hex(r.return_address_slot) if r.return_address_slot else '未捕获'}"
                   f" 覆盖={r.return_address_overwritten}"
                   f" 写入={r.bytes_written}B (超容量 {r.bytes_past_capacity}B)"
                   f" 指令={r.instructions} 停止={r.stopped_at}{approx}")

    click.echo(f"[*] {Path(elf).name}  {func_name} @ {hex(cs.address)}  "
               f"容量={cap if cap else 'unknown'}  输入={len(payload)}B  入口={hex(start)}")
    _line("原版  ", orig)
    if patched is not None:
        _line("补丁后", patched)
        click.echo("[✓] 结论: 漏洞真实存在, 且补丁已阻断" if report["fixed"]
                   else "[?] 结论: 未能形成「漏洞→已修复」的完整证据链")
    elif orig.verdict == "vulnerable":
        click.echo("[!] 该输入已覆盖返回地址 —— 可用同一输入对补丁后文件跑 --against 做对照")
    if output:
        click.echo(f"[✓] 报告: {output}")


if __name__ == "__main__":
    main()
