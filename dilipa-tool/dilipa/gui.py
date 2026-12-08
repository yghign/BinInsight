"""Dilipa GUI — tkinter 桌面界面。

支持的流程:
  1. 打开 ELF 或 PE 文件 (按 magic 自动识别)
  2. 扫描: ELF 走全部可执行段, PE 走 IAT 导入调用识别
  3. 结果展示: 危险调用表 / 全部调用表 / 反汇编 / 伪 C
     双击表格行可跳转到反汇编对应地址
  4. 导出 JSON / SARIF (GitHub Code Scanning 可读)
  5. 动态验证 (仅 x86-64 ELF): 对选中的危险调用跑 Unicorn, 看返回地址是否被覆盖

不依赖 Kali、不依赖 WSL、不依赖 gcc —— 纯 Python + pyelftools + capstone。
"""
from __future__ import annotations

import json
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

from . import __version__
from .cli import _scan_one, _enclosing_func
from .disassembler import UnsupportedArchError
from .elf_parser import parse_elf
from .pe_parser import PeFormatError
from .pe_scan import scan_pe
from .report import render_html, summarize
from .sarif import to_sarif


APP_TITLE = f"Dilipa v{__version__} — 二进制漏洞扫描与微补丁工具"

# Notebook 页索引
TAB_DANGER = 0
TAB_ALL_CALLS = 1
TAB_DISASM = 2
TAB_PSEUDO = 3

# 反汇编视图超过这个行数时, 只渲染危险调用附近上下文 (避免界面卡顿)
# 5 万行以内一次性插入 Text 约 1 秒, 体验可接受; 超过再裁剪.
_DISASM_FULL_LIMIT = 50000
_DISASM_CONTEXT = 15


def _detect_kind(path: str) -> str | None:
    """按文件头 magic 识别格式: 'elf' / 'pe' / None."""
    try:
        with open(path, "rb") as f:
            head = f.read(4)
    except OSError:
        return None
    if head == b"\x7fELF":
        return "elf"
    if head[:2] == b"MZ":
        return "pe"
    return None


def _call_name(call: dict) -> str:
    """优先展示 demangle 后的函数名 (PE 的 C++ 修饰名 → 可读签名)."""
    return call.get("target_func_display") or call.get("target_func") or "(未解析)"


class DilipaApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("1320x860")
        self.minsize(1080, 680)

        self.current_path: str | None = None
        self.current_kind: str | None = None
        self.current_info = None          # ElfInfo (PE 暂不保留)
        self._report: dict | None = None
        self._addr_line: dict[int, int] = {}      # call 地址(int) → 反汇编行号
        self._row_call: dict[str, dict] = {}      # Treeview iid → call dict
        self._all_row_call: dict[str, dict] = {}

        # Tkinter 不是线程安全的: 子线程只把结果放进队列,
        # 由主线程的 _poll 统一消费并更新 UI. 直接跨线程调 after/widget 会静默失效.
        self._ui_q: queue.Queue = queue.Queue()
        self._polling = False
        self._scanning = False

        self._build_ui()

    # ── UI 搭建 ──────────────────────────────────────────────
    def _build_ui(self) -> None:
        self._apply_theme()

        # ── 工具条 ──
        toolbar = ttk.Frame(self, padding=(12, 10, 12, 6))
        toolbar.pack(side="top", fill="x")

        ttk.Button(toolbar, text="打开文件", command=self._on_open).pack(side="left")
        self._path_var = tk.StringVar(value="(未选择文件)")
        ttk.Label(toolbar, textvariable=self._path_var, foreground="#5b6673").pack(
            side="left", padx=(12, 0)
        )

        ttk.Separator(toolbar, orient="vertical").pack(side="left", fill="y", padx=14)

        self._btn_analyze = ttk.Button(
            toolbar, text="扫描", style="Accent.TButton",
            command=self._on_analyze, state="disabled",
        )
        self._btn_analyze.pack(side="left")
        self._btn_prove = ttk.Button(
            toolbar, text="动态验证", command=self._on_prove, state="disabled"
        )
        self._btn_prove.pack(side="left", padx=(6, 0))
        self._btn_pseudo = ttk.Button(
            toolbar, text="生成伪 C", command=self._on_pseudo_c, state="disabled"
        )
        self._btn_pseudo.pack(side="left", padx=(6, 0))

        ttk.Separator(toolbar, orient="vertical").pack(side="left", fill="y", padx=14)

        self._btn_json = ttk.Button(
            toolbar, text="导出 JSON", command=self._on_export_json, state="disabled"
        )
        self._btn_json.pack(side="left")
        self._btn_sarif = ttk.Button(
            toolbar, text="导出 SARIF", command=self._on_export_sarif, state="disabled"
        )
        self._btn_sarif.pack(side="left", padx=(6, 0))
        self._btn_html = ttk.Button(
            toolbar, text="导出 HTML", command=self._on_export_html, state="disabled"
        )
        self._btn_html.pack(side="left", padx=(6, 0))

        # ── 主体 ──
        body = ttk.Frame(self, padding=(12, 0, 12, 6))
        body.pack(side="top", fill="both", expand=True)

        left = ttk.LabelFrame(body, text="概览", padding=8)
        left.pack(side="left", fill="y")
        self._info_text = scrolledtext.ScrolledText(
            left, width=40, height=28, wrap="word", state="disabled",
            font=("Consolas", 10), background="#ffffff", foreground="#1f2328",
            borderwidth=0, highlightthickness=0,
        )
        self._info_text.pack(fill="both", expand=True)
        self._info_text.tag_configure("title", foreground="#0550ae")
        self._info_text.tag_configure("warn", foreground="#bc4c00")
        self._info_text.tag_configure("ok", foreground="#1a7f37")
        self._info_text.tag_configure("muted", foreground="#6e7781")

        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True, padx=(10, 0))

        self._nb = ttk.Notebook(right)
        self._nb.pack(fill="both", expand=True)

        # Tab 0: 危险调用
        self._tree = self._build_call_tree(
            self._nb, "危险调用", ("addr", "func", "cwe", "risk", "section", "safe_alt", "suggest"),
            [("地址", 100), ("危险函数", 130), ("CWE", 85), ("栈风险", 90),
             ("段", 75), ("安全替代", 150), ("修复建议", 250)],
        )
        # Tab 1: 全部调用
        self._all_tree = self._build_call_tree(
            self._nb, "全部调用", ("addr", "func", "section", "cwe", "mark"),
            [("地址", 110), ("函数", 170), ("段", 85), ("CWE", 85), ("判定", 80)],
        )

        # Tab 2: 反汇编
        tab_dis = ttk.Frame(self._nb, padding=6)
        self._nb.add(tab_dis, text="反汇编")
        self._disasm_text = scrolledtext.ScrolledText(
            tab_dis, wrap="none", state="disabled",
            font=("Consolas", 11), background="#ffffff", foreground="#1f2328",
            borderwidth=0, highlightthickness=0,
        )
        self._disasm_text.pack(fill="both", expand=True)
        self._disasm_text.tag_configure("addr", foreground="#0550ae")
        self._disasm_text.tag_configure("call", foreground="#cf222e")
        self._disasm_text.tag_configure("danger", background="#ffebe9")
        self._disasm_text.tag_configure("gap", foreground="#6e7781")
        self._disasm_text.tag_configure("highlight", background="#fff8c5")

        # Tab 3: 伪 C
        tab_c = ttk.Frame(self._nb, padding=6)
        self._nb.add(tab_c, text="伪 C")
        self._pseudo_text = scrolledtext.ScrolledText(
            tab_c, wrap="word", state="disabled",
            font=("Consolas", 12), background="#ffffff", foreground="#1f2328",
            borderwidth=0, highlightthickness=0,
        )
        self._pseudo_text.pack(fill="both", expand=True)
        self._pseudo_text.tag_configure("danger", foreground="#cf222e")
        self._pseudo_text.tag_configure("comment", foreground="#6e7781")

        # 状态栏
        self._status_var = tk.StringVar(value="就绪 — 打开一个 ELF 或 PE 文件开始分析")
        ttk.Label(self, textvariable=self._status_var, anchor="w", padding=(12, 5),
                  foreground="#5b6673").pack(side="bottom", fill="x")

    def _build_call_tree(self, notebook, title: str, cols: tuple[str, ...],
                         widths: list[tuple[str, int]]) -> ttk.Treeview:
        frame = ttk.Frame(notebook, padding=6)
        notebook.add(frame, text=title)

        inner = ttk.Frame(frame)
        tree = ttk.Treeview(inner, columns=cols, show="headings", selectmode="browse")
        for (label, width), col in zip(widths, cols):
            tree.heading(col, text=label)
            anchor = "center" if col in ("addr", "cwe", "risk", "mark", "section") else "w"
            tree.column(col, width=width, minwidth=50, anchor=anchor,
                        stretch=(col in ("suggest", "func")))

        tree.tag_configure("odd", background="#f7f9fc")
        tree.tag_configure("danger", foreground="#b91c1c")

        # 横向滚动条: 窗口变窄时最右侧列不会被裁掉
        hsb = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
        hsb.pack(side="bottom", fill="x")
        inner.pack(side="top", fill="both", expand=True)

        vsb = ttk.Scrollbar(inner, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        tree.bind("<Double-1>", self._on_row_double_click)
        return tree

    def _apply_theme(self) -> None:
        """Clam 主题 + 统一字体与按钮层级 (字号整体放大, 便于阅读)."""
        try:
            self.tk.call("tk", "scaling", 1.3)
        except tk.TclError:
            pass
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(".", font=("Segoe UI", 10))
        style.configure("TButton", padding=(11, 6), font=("Segoe UI", 10))
        style.configure("Accent.TButton", padding=(13, 6), font=("Segoe UI", 10, "bold"))
        style.configure("Treeview", font=("Segoe UI", 10), rowheight=29,
                        background="white", fieldbackground="white")
        style.configure("Treeview.Heading", font=("Segoe UI", 10, "bold"),
                        background="#eef2f7", relief="flat")
        style.map("Treeview.Heading", background=[("active", "#e2e8f0")])
        style.map("Treeview", background=[("selected", "#cfe3ff")],
                  foreground=[("selected", "#0b1a2b")])
        style.configure("TLabelframe.Label", font=("Segoe UI", 10, "bold"), foreground="#33475b")

    # ── 事件处理 ──────────────────────────────────────────────
    def _on_open(self) -> None:
        path = filedialog.askopenfilename(
            title="选择二进制文件 (ELF / PE)",
            filetypes=[
                ("支持的二进制", "*.elf *.so *.out *.exe *.dll"),
                ("ELF 文件", "*.elf *.so *.out"),
                ("PE 文件", "*.exe *.dll"),
                ("所有文件", "*.*"),
            ],
        )
        if not path:
            return
        kind = _detect_kind(path)
        if kind is None:
            messagebox.showwarning("格式不支持", "只支持 ELF (\\x7fELF) 或 PE (MZ) 文件。")
            return

        self.current_path = path
        self.current_kind = kind
        self.current_info = None
        self._report = None
        self._path_var.set(path)
        self.title(f"{APP_TITLE} — {Path(path).name}")

        for btn in (self._btn_analyze, self._btn_pseudo, self._btn_json, self._btn_sarif,
                    self._btn_prove, self._btn_html):
            btn.config(state="normal")
        self._status_var.set(
            f"已加载 {Path(path).name} ({kind.upper()}) — 点击「扫描」开始"
        )
        self._reset_panels()

    def _on_analyze(self) -> None:
        if not self.current_path or self._scanning:
            return
        self._scanning = True
        self._btn_analyze.config(state="disabled")
        self._status_var.set("正在扫描…")
        threading.Thread(
            target=self._worker_scan,
            args=(self.current_path, self.current_kind),
            daemon=True,
        ).start()
        self._start_poll()

    def _worker_scan(self, path: str, kind: str | None) -> None:
        """后台线程: 只做计算, 结果放进队列; 绝不在子线程碰任何控件."""
        try:
            if kind == "pe":
                report = scan_pe(path, with_instructions=True)
                info = None
            else:
                report = _scan_one(path, with_instructions=True)
                info = parse_elf(path)
        except PeFormatError as e:
            self._ui_q.put(("err", "PE 解析失败", str(e)))
            return
        except UnsupportedArchError as e:
            self._ui_q.put(("err", "架构暂不支持",
                            f"{e}\n\n可改用 Ghidra / radare2 反汇编；"
                            f"或用 samples/test-minimal.elf 验证工具流程。"))
            return
        except RuntimeError as e:
            self._ui_q.put(("err", "扫描失败", str(e)))
            return
        except Exception as e:  # noqa: BLE001 — 后台线程必须兜住异常, 否则静默死亡
            self._ui_q.put(("err", "扫描失败", f"{type(e).__name__}: {e}"))
            return
        self._ui_q.put(("scan_ok", report, info))

    def _start_poll(self) -> None:
        if not self._polling:
            self._polling = True
            self.after(80, self._poll)

    def _poll(self) -> None:
        """主线程: 消费后台结果并更新 UI."""
        try:
            msg = self._ui_q.get_nowait()
        except queue.Empty:
            self.after(80, self._poll)
            return
        self._polling = False
        tag = msg[0]

        if tag == "scan_ok":
            _, report, info = msg
            self._report = report
            self.current_info = info
            self._scanning = False
            self._btn_analyze.config(state="normal")
            try:
                self._render_all(report)
            except Exception as e:  # noqa: BLE001 — 渲染失败必须让用户看见
                self._status_var.set(f"渲染失败: {type(e).__name__}: {e}")
                messagebox.showerror("渲染失败", f"{type(e).__name__}: {e}")
        elif tag == "err":
            _, title, detail = msg
            self._scanning = False
            self._btn_analyze.config(state="normal")
            self._status_var.set(f"{title}: {detail.splitlines()[0]}")
            messagebox.showerror(title, detail)
        elif tag == "prove_ok":
            _, result, call, cap = msg
            self._prove_done(result, None, call, cap)
        elif tag == "prove_err":
            _, err = msg
            self._prove_done(None, err)

    def _fail(self, title: str, detail: str) -> None:
        """主线程调用 (保留给直接调用的场景)."""
        self._status_var.set(f"{title}: {detail.splitlines()[0]}")
        messagebox.showerror(title, detail)

    def _on_row_double_click(self, event) -> None:
        tree = event.widget
        iid = tree.identify_row(event.y)
        if not iid:
            return
        self._jump_to_call(tree, iid)

    def _jump_to_call(self, tree: ttk.Treeview, iid: str) -> None:
        mapping = self._row_call if tree is self._tree else self._all_row_call
        call = mapping.get(iid)
        if not call:
            return
        try:
            addr = int(call["address"], 16)
        except (ValueError, TypeError):
            return
        line = self._addr_line.get(addr)
        if line is None:
            self._status_var.set(f"{call['address']} 不在反汇编视图中 (上下文裁剪模式)")
            return
        self._nb.select(TAB_DISASM)
        self._disasm_text.tag_remove("highlight", "1.0", "end")
        self._disasm_text.see(f"{line}.0")
        self._disasm_text.tag_add("highlight", f"{line}.0", f"{line}.end")
        self._status_var.set(f"已定位 {call['target_func']} @ {call['address']}")

    def _on_prove(self) -> None:
        if not self._report:
            messagebox.showinfo("提示", "请先扫描")
            return
        report = self._report
        if self.current_kind == "pe":
            messagebox.showinfo(
                "PE 仅支持静态扫描",
                "动态验证需要 Unicorn 模拟执行目标程序, 目前只实现了 x86-64 ELF 的\n"
                "装载、重定位与 libc 初始化。\n\n"
                "PE 文件请使用静态扫描结果 (危险调用表 / 全部调用 / SARIF 报告)。\n"
                "若要验证 PE 的实际可利用性, 建议用 IDA/Ghidra 或 WinDbg 动态调。",
            )
            return
        if not report or report.get("arch") != "x86-64":
            messagebox.showinfo(
                "仅静态",
                f"动态验证只支持 x86-64 ELF。\n"
                f"当前: {report.get('e_type') if report else '?'} / "
                f"{report.get('arch') if report else '?'}。\n"
                f"该文件仍可用静态扫描结果。",
            )
            return

        call = self._selected_call()
        if call is None:
            messagebox.showinfo("提示", "请先在「危险调用」或「全部调用」表里选中一行")
            return
        if not call.get("is_dangerous"):
            messagebox.showinfo("提示", f"{call['target_func']} 不是危险函数，无需动态验证")
            return
        if not call.get("prove_supported"):
            messagebox.showinfo(
                "不支持动态验证",
                f"{call['target_func']} ({call.get('cwe')}) 不属于栈溢出类，\n"
                f"Unicorn 只能验证「输入越界写覆盖返回地址」。",
            )
            return

        cap = call.get("stack_capacity") or 64
        payload = b"A" * max(64, cap * 2)
        self._status_var.set(f"正在动态验证 {call['target_func']} @ {call['address']} …")
        self._btn_prove.config(state="disabled")
        threading.Thread(target=self._worker_prove, args=(call, cap, payload), daemon=True).start()
        self._start_poll()

    def _selected_call(self) -> dict | None:
        for tree, mapping in ((self._tree, self._row_call), (self._all_tree, self._all_row_call)):
            sel = tree.selection()
            if sel:
                return mapping.get(sel[0])
        return None

    def _worker_prove(self, call: dict, cap: int, payload: bytes) -> None:
        """后台线程: 只跑模拟, 结果入队."""
        try:
            from .emulate import ElfEmulator, EmulationError
        except ImportError as e:
            self._ui_q.put(("prove_err", f"缺少 unicorn: {e}"))
            return

        try:
            addr = int(call["address"], 16)
            targets = []
            for c in (self._report or {}).get("calls", []):
                ta = c.get("target_addr")
                if ta:
                    try:
                        targets.append(int(ta, 16))
                    except (ValueError, TypeError):
                        pass
            entry = _enclosing_func(self.current_path, addr, targets)
            if entry is None and self.current_info is not None:
                entry = self.current_info.entry
            if entry is None:
                raise EmulationError("无法确定函数入口, 请用 CLI 的 --entry 指定")

            emu = ElfEmulator(self.current_path, payload, capacity=cap)
            result = emu.run(entry, addr, call["target_func"], intercept=True)
        except EmulationError as e:
            self._ui_q.put(("prove_err", f"无法建立执行镜像: {e}"))
            return
        except Exception as e:  # noqa: BLE001
            self._ui_q.put(("prove_err", f"{type(e).__name__}: {e}"))
            return

        self._ui_q.put(("prove_ok", result, call, cap))

    def _prove_done(self, result, error: str | None, call: dict | None = None,
                    cap: int | None = None) -> None:
        self._btn_prove.config(state="normal")
        if error:
            self._status_var.set(f"动态验证失败: {error}")
            messagebox.showerror("动态验证失败", error)
            return

        icon = {"vulnerable": "VULNERABLE", "safe": "SAFE",
                "inconclusive": "INCONCLUSIVE"}.get(result.verdict, "?")
        detail = (
            f"{call['target_func']} @ {call['address']}  容量={cap}\n\n"
            f"判定: {icon}\n原因: {result.reason}\n\n"
            f"返回地址覆盖: {result.return_address_overwritten}\n"
            f"写入字节: {result.bytes_written} (超容量 {result.bytes_past_capacity})\n"
            f"执行指令: {result.instructions}\n停止于: {result.stopped_at}"
        )
        self._status_var.set(f"动态验证: {icon} — {result.reason}")
        if result.verdict == "vulnerable":
            messagebox.showwarning("动态验证: 漏洞可复现", detail)
        else:
            messagebox.showinfo(f"动态验证: {icon}", detail)

    def _on_pseudo_c(self) -> None:
        if not self._report:
            messagebox.showinfo("提示", "请先扫描")
            return
        self._render_pseudo(self._make_pseudo(self._report))
        self._nb.select(TAB_PSEUDO)

    def _make_pseudo(self, report: dict) -> str:
        name = Path(report.get("path", "?")).name
        lines = [
            "// Dilipa 自动生成的调用清单（简化伪 C）",
            f"// 文件: {name}  arch={report.get('arch')}  type={report.get('e_type')}",
            "// 说明: 仅展示危险调用的语义; 参数未做数据流恢复",
            "",
            "void lifted_function() {",
        ]
        dangerous = report.get("dangerous") or []
        calls = report.get("calls") or []
        if not calls:
            lines.append("  // 未识别到任何调用")
        else:
            limit = 500
            if not dangerous:
                lines.append("  // 本文件未发现危险函数, 以下为全部调用清单")
            lines.append(
                f"  // 共 {len(calls)} 处调用, 展示前 {min(limit, len(calls))} 条"
                f" (危险行标红)"
            )
            for c in calls[:limit]:
                sec = c.get("section") or "?"
                addr = c.get("address", "")
                func = _call_name(c)
                if c.get("is_dangerous"):
                    hint = f"   // 建议: {c['safe_alt']}" if c.get("safe_alt") else ""
                    lines.append(
                        f"  [危险] {func}(...);   // {addr} @ {sec}{hint}"
                    )
                else:
                    lines.append(f"         {func}(...);   // {addr} @ {sec}")
            if len(calls) > limit:
                lines.append(f"  // ... 其余 {len(calls) - limit} 条省略, "
                             f"见「全部调用」表或导出 JSON")
        lines.append("}")
        return "\n".join(lines)

    def _clean_report(self) -> dict:
        rep = dict(self._report or {})
        rep.pop("_instructions", None)
        rep["summary"] = summarize(rep)
        return rep

    def _on_export_json(self) -> None:
        if not self._report:
            messagebox.showinfo("提示", "请先扫描")
            return
        path = filedialog.asksaveasfilename(
            title="导出 JSON 报告",
            defaultextension=".json",
            initialfile="dilipa-report.json",
            filetypes=[("JSON", "*.json")],
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(self._clean_report(), f, indent=2, ensure_ascii=False)
            messagebox.showinfo("导出成功", f"已保存到 {path}")
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("导出失败", str(e))

    def _on_export_sarif(self) -> None:
        if not self._report:
            messagebox.showinfo("提示", "请先扫描")
            return
        path = filedialog.asksaveasfilename(
            title="导出 SARIF 报告",
            defaultextension=".sarif",
            initialfile="dilipa-report.sarif",
            filetypes=[("SARIF", "*.sarif"), ("JSON", "*.json")],
        )
        if not path:
            return
        try:
            doc = to_sarif([self._clean_report()], __version__)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(doc, f, indent=2, ensure_ascii=False)
            messagebox.showinfo("导出成功", f"已保存 SARIF 到 {path}\n可导入 GitHub Code Scanning / VSCode")
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("导出失败", str(e))

    def _on_export_html(self) -> None:
        if not self._report:
            messagebox.showinfo("提示", "请先扫描")
            return
        path = filedialog.asksaveasfilename(
            title="导出 HTML 报告",
            defaultextension=".html",
            initialfile="dilipa-report.html",
            filetypes=[("HTML", "*.html"), ("所有文件", "*.*")],
        )
        if not path:
            return
        try:
            doc = render_html([self._clean_report()], __version__)
            with open(path, "w", encoding="utf-8") as f:
                f.write(doc)
            messagebox.showinfo(
                "导出成功",
                f"已保存到 {path}\n可直接用浏览器打开或打印（报告自包含，无外部依赖）",
            )
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("导出失败", str(e))

    # ── 渲染 ──────────────────────────────────────────────────
    def _reset_panels(self) -> None:
        for tree in (self._tree, self._all_tree):
            for item in tree.get_children():
                tree.delete(item)
        self._row_call.clear()
        self._all_row_call.clear()
        self._addr_line.clear()
        for widget in (self._info_text, self._disasm_text, self._pseudo_text):
            widget.config(state="normal")
            widget.delete("1.0", "end")
            widget.config(state="disabled")

    def _render_all(self, report: dict) -> None:
        self._render_info(report)
        self._render_danger_table(report)
        self._render_all_calls_table(report)
        self._render_disasm(report)

        # 动态验证按钮不做禁用: 能力边界用弹窗说明比灰按钮更清楚
        self._btn_prove.config(state="normal")

        dangerous = report.get("dangerous") or []
        calls = report.get("calls") or []
        if dangerous:
            hint = ""
        elif calls:
            hint = " · 未发现危险函数"
        else:
            hint = " · 未解析到任何调用 (可能是 .NET/加壳/非原生代码)"
        if report.get("dotnet"):
            hint += " · 注意: .NET 托管程序, 反汇编仅供参考"
        self._status_var.set(
            f"完成 — 文件类型 {report.get('e_type')} · 架构 {report.get('arch')}/{report.get('bits')}位"
            f" · 指令 {report.get('instruction_count')} 条"
            f" · 调用 {len(calls)} 处 · 危险 {len(dangerous)} 处{hint}"
        )
        if dangerous:
            self._nb.select(TAB_DANGER)
        else:
            self._nb.select(TAB_ALL_CALLS)

    def _render_info(self, report: dict) -> None:
        t = self._info_text
        t.config(state="normal")
        t.delete("1.0", "end")

        def add(text: str, tag: str | None = None) -> None:
            t.insert("end", text, tag)

        add("文件\n", "title")
        add(f"  {Path(report.get('path', '?')).name}\n\n")
        add("基本信息\n", "title")
        add(f"  类型:   {report.get('e_type')}\n")
        add(f"  架构:   {report.get('arch')} ({report.get('bits')}-bit, {report.get('endian')})\n")
        if report.get("dotnet"):
            add("  托管:   是 (.NET / IL)\n", "warn")
            add("          .text 是 IL 字节码, x86 反汇编\n", "warn")
            add("          结果仅供参考, 危险判定可能失真\n", "warn")
        add(f"  入口:   {report.get('entry')}\n")
        sections = report.get("scanned_sections") or []
        add(f"  代码段: {', '.join(sections) if sections else '(无)'}  (可执行)\n")
        all_secs = report.get("sections") or []
        if report.get("e_type") == "pe" and all_secs:
            data_secs = [s for s in all_secs if s not in sections]
            add(f"  数据段: {', '.join(data_secs)}\n", "muted")
            add("  说明: 只有执行属性的段会被反汇编,\n", "muted")
            add("        PE 通常只有 .text 可执行\n", "muted")
        elif all_secs:
            add(f"  全部段: {len(all_secs)} 个\n", "muted")
        add(f"  指令:   {report.get('instruction_count')}\n")
        add(f"  调用:   {len(report.get('calls') or [])}\n")

        if report.get("e_type") == "pe":
            add("\nPE 导入\n", "title")
            add(f"  导入函数: {report.get('import_count')}\n")
            add(f"  DLL 数:   {len(report.get('import_dlls') or [])}\n")
            add(f"  IAT 槽:   {report.get('iat_slots')}\n")
        else:
            plt = report.get("plt") or {}
            add("\nELF 符号\n", "title")
            add(f"  PLT stub: {plt.get('resolved')}\n")
            add(f"  静态函数: {plt.get('static_func_symbols')}\n")
            add(f"  GOT 槽:   {plt.get('got_slots')}\n")

        dangerous = report.get("dangerous") or []
        add("\nCWE 分布\n", "title")
        if dangerous:
            counts: dict[str, int] = {}
            for c in dangerous:
                key = c.get("cwe") or "unknown"
                counts[key] = counts.get(key, 0) + 1
            for cwe, n in sorted(counts.items(), key=lambda kv: -kv[1]):
                add(f"  {cwe:<10} {n}\n")
        else:
            add("  (无危险调用)\n", "ok")

        add("\nTop 危险函数\n", "title")
        if dangerous:
            fcount: dict[str, int] = {}
            for c in dangerous:
                fcount[c["target_func"]] = fcount.get(c["target_func"], 0) + 1
            for func, n in sorted(fcount.items(), key=lambda kv: -kv[1])[:8]:
                add(f"  {func:<14} {n}\n")
        else:
            add("  —\n")

        add("\n能力提示\n", "title")
        if self.current_kind == "elf" and report.get("arch") == "x86-64":
            add("  动态验证: 可用 (x86-64 ELF)\n", "ok")
        elif report.get("e_type") == "pe":
            add("  动态验证: 不可用 — PE 目前仅静态\n", "warn")
        else:
            add(f"  动态验证: 不可用 — {report.get('arch')} 暂不支持\n", "warn")
        add("  双击表格行 → 跳转反汇编\n")
        add("  选中危险行 → 点「动态验证」\n")

        t.config(state="disabled")

    def _render_danger_table(self, report: dict) -> None:
        tree = self._tree
        for item in tree.get_children():
            tree.delete(item)
        self._row_call.clear()

        for i, c in enumerate(report.get("dangerous") or []):
            cap = c.get("stack_capacity")
            risk = {"high": "高", "medium": "中"}.get(c.get("risk_level") or "", "—")
            if cap and c.get("risk_level") == "high":
                risk = f"高 ({cap}B)"
            suggest = self._suggest_fix(c)
            tags = ["danger"] if c.get("risk_level") == "high" else []
            if i % 2 == 1:
                tags.append("odd")
            iid = tree.insert("", "end", tags=tuple(tags), values=(
                c.get("address", ""),
                _call_name(c),
                c.get("cwe") or "",
                risk,
                c.get("section") or "",
                c.get("safe_alt") or "",
                suggest,
            ))
            self._row_call[iid] = c

    def _render_all_calls_table(self, report: dict) -> None:
        tree = self._all_tree
        for item in tree.get_children():
            tree.delete(item)
        self._all_row_call.clear()

        for i, c in enumerate(report.get("calls") or []):
            tags = ["danger"] if c.get("is_dangerous") else []
            if i % 2 == 1:
                tags.append("odd")
            iid = tree.insert("", "end", tags=tuple(tags), values=(
                c.get("address", ""),
                _call_name(c),
                c.get("section") or "",
                c.get("cwe") or "—",
                "危险" if c.get("is_dangerous") else "非危险",
            ))
            self._all_row_call[iid] = c

    def _suggest_fix(self, c: dict) -> str:
        safe = c.get("safe_alt")
        func = c.get("target_func") or ""
        if not safe:
            return ""
        mapping = {
            "strcpy": "strncpy(dst, src, sizeof(dst)-1); dst[sizeof(dst)-1]=0;",
            "strcat": "strncat(dst, src, sizeof(dst)-strlen(dst)-1);",
            "gets": "fgets(buf, sizeof(buf), stdin);",
            "sprintf": "snprintf(buf, sizeof(buf), fmt, ...);",
            "memcpy": "先校验 size <= sizeof(dst) 再拷贝",
            "memmove": "先校验 size <= sizeof(dst) 再拷贝",
        }
        return mapping.get(func, safe)

    def _render_disasm(self, report: dict) -> None:
        instructions = report.get("_instructions") or []
        calls = report.get("calls") or []
        danger_addrs = set()
        call_func: dict[int, str] = {}
        for c in calls:
            try:
                a = int(c["address"], 16)
            except (ValueError, TypeError):
                continue
            call_func[a] = c.get("target_func") or ""
            if c.get("is_dangerous"):
                danger_addrs.add(a)

        self._addr_line.clear()
        t = self._disasm_text
        t.config(state="normal")
        t.delete("1.0", "end")

        if not instructions:
            t.insert("end", "(无反汇编结果)")
            t.config(state="disabled")
            return

        # 大文件只渲染危险调用附近上下文, 避免界面卡顿
        total = len(instructions)
        keep: set[int] | None = None
        if total > _DISASM_FULL_LIMIT:
            keep = set()
            for idx, ins in enumerate(instructions):
                try:
                    if int(ins["addr"], 16) in danger_addrs:
                        lo = max(0, idx - _DISASM_CONTEXT)
                        hi = min(total, idx + _DISASM_CONTEXT + 1)
                        keep.update(range(lo, hi))
                except (ValueError, TypeError, KeyError):
                    continue
            if not keep:                      # 没有危险调用时退化为前 2000 行
                keep = set(range(min(total, 2000)))

        # 裁剪模式的提示行先占第 1 行, 后续行号要整体 +1
        offset = 0
        if keep is not None:
            t.insert("end", f"// 共 {total} 条指令, 已裁剪为危险调用附近上下文 "
                            f"(双击表格仍可定位)\n", "gap")
            offset = 1

        lines: list[str] = []
        line_danger: list[int] = []
        line_call: list[int] = []
        prev_kept = None

        for idx, ins in enumerate(instructions):
            if keep is not None and idx not in keep:
                continue
            if prev_kept is not None and idx != prev_kept + 1:
                lines.append("        ...")
            prev_kept = idx

            addr_hex = ins.get("addr", "")
            mnemonic = ins.get("mnemonic", "")
            op_str = ins.get("op_str", "")
            lines.append(f"{addr_hex}  {mnemonic:<7} {op_str}")
            line_no = offset + len(lines)

            try:
                addr_int = int(addr_hex, 16)
            except (ValueError, TypeError):
                addr_int = -1
            if addr_int >= 0:
                self._addr_line[addr_int] = line_no
            if addr_int in danger_addrs:
                line_danger.append(line_no)
            elif addr_int in call_func:
                line_call.append(line_no)

        t.insert("end", "\n".join(lines))
        for ln in line_call:
            t.tag_add("call", f"{ln}.0", f"{ln}.end")
        for ln in line_danger:
            t.tag_add("danger", f"{ln}.0", f"{ln}.end")
            t.tag_add("call", f"{ln}.0", f"{ln}.end")

        t.config(state="disabled")

    def _render_pseudo(self, pseudo_c: str) -> None:
        t = self._pseudo_text
        t.config(state="normal")
        t.delete("1.0", "end")
        for raw in pseudo_c.split("\n"):
            line = raw + "\n"
            if raw.lstrip().startswith("//"):
                t.insert("end", line, "comment")
            elif "[危险]" in raw:
                t.insert("end", line, "danger")
            else:
                t.insert("end", line)
        t.config(state="disabled")


def run_gui() -> None:
    app = DilipaApp()
    app.mainloop()


if __name__ == "__main__":
    run_gui()
