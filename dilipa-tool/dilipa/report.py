"""报告渲染 —— 把扫描结果变成给人看的 HTML / 结构化摘要.

JSON 与 SARIF 面向机器 (CI / 编辑器), 本模块面向人:
  - render_html: 自包含单文件 HTML (内联 CSS, 无外部依赖), 适合演示/打印/存档
  - summarize:   给 JSON 报告补一个 summary 段 (结论 + CWE 分布 + Top 函数)

设计取舍:
  - 不引入前端框架/图表库, 条形图用 div 宽度百分比实现, 离线可用;
  - 所有动态文本统一 html.escape, 避免二进制里的字符串注入标记;
  - 多文件 (scan-dir) 与单文件共用一套模板, 顶部自动切换汇总/单文件视图.
"""
from __future__ import annotations

import html
from collections import Counter
from datetime import datetime
from pathlib import Path


def summarize(report: dict) -> dict:
    """给单份扫描报告生成摘要 (供 JSON 导出与 HTML 复用)."""
    dangerous = report.get("dangerous") or []
    calls = report.get("calls") or []

    by_cwe: Counter = Counter(c.get("cwe") or "unknown" for c in dangerous)
    by_func: Counter = Counter(c.get("target_func") or "unknown" for c in dangerous)

    return {
        "verdict": "has-danger" if dangerous else "clean",
        "dangerous_count": len(dangerous),
        "call_count": len(calls),
        "instruction_count": report.get("instruction_count"),
        "cwe_distribution": dict(by_cwe.most_common()),
        "top_functions": [{"func": f, "count": n} for f, n in by_func.most_common(10)],
    }


def _e(text) -> str:
    return html.escape(str(text), quote=True)


def _call_name(c: dict) -> str:
    """优先展示 demangle 后的函数名 (PE 的 C++ 修饰名 → 可读签名)."""
    return c.get("target_func_display") or c.get("target_func") or ""


def _badge(dangerous_count: int) -> str:
    if dangerous_count:
        return f'<span class="badge danger">发现 {dangerous_count} 处危险调用</span>'
    return '<span class="badge ok">未发现危险调用</span>'


def _cards(items: list[tuple[str, str]]) -> str:
    cells = "".join(
        f'<div class="card"><div class="k">{_e(k)}</div><div class="v">{_e(v)}</div></div>'
        for k, v in items
    )
    return f'<div class="cards">{cells}</div>'


def _cwe_bars(dist: dict[str, int]) -> str:
    if not dist:
        return '<p class="empty">无</p>'
    top = max(dist.values())
    rows = []
    for cwe, n in dist.items():
        pct = max(4, round(n * 100 / top))
        rows.append(
            f'<div class="bar-row"><span class="mono">{_e(cwe)}</span>'
            f'<div class="bar"><i style="width:{pct}%"></i></div>'
            f'<span class="num">{n}</span></div>'
        )
    return "".join(rows)


def _danger_table(dangerous: list[dict]) -> str:
    if not dangerous:
        return '<p class="empty">未发现危险调用</p>'
    rows = []
    for c in dangerous:
        cap = c.get("stack_capacity")
        risk = {"high": "高", "medium": "中"}.get(c.get("risk_level") or "", "—")
        if risk == "高" and cap:
            risk = f"高（{cap}B）"
        rows.append(
            "<tr>"
            f'<td class="mono">{_e(c.get("address", ""))}</td>'
            f'<td class="mono"><b>{_e(_call_name(c))}</b></td>'
            f'<td class="mono">{_e(c.get("cwe") or "—")}</td>'
            f'<td class="center">{_e(risk)}</td>'
            f'<td class="mono">{_e(c.get("section") or "—")}</td>'
            f'<td>{_e(c.get("safe_alt") or "")}</td>'
            "</tr>"
        )
    return (
        "<table><thead><tr>"
        "<th>地址</th><th>危险函数</th><th>CWE</th><th>栈风险</th><th>段</th><th>安全替代</th>"
        "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>"
    )


def _all_calls_table(calls: list[dict]) -> str:
    if not calls:
        return '<p class="empty">未识别到任何调用</p>'
    rows = []
    for c in calls[:1000]:
        mark = "危险" if c.get("is_dangerous") else "非危险"
        cls = "danger" if c.get("is_dangerous") else "muted"
        rows.append(
            "<tr>"
            f'<td class="mono">{_e(c.get("address", ""))}</td>'
            f'<td class="mono">{_e(_call_name(c) or "(未解析)")}</td>'
            f'<td class="mono">{_e(c.get("section") or "—")}</td>'
            f'<td class="mono">{_e(c.get("cwe") or "—")}</td>'
            f'<td class="center {cls}">{_e(mark)}</td>'
            "</tr>"
        )
    tail = ""
    if len(calls) > 1000:
        tail = f'<p class="empty">其余 {len(calls) - 1000} 条已省略，完整数据见 JSON 报告</p>'
    return (
        "<table><thead><tr>"
        "<th>地址</th><th>函数</th><th>段</th><th>CWE</th><th>判定</th>"
        "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>" + tail
    )


_CSS = """
:root{--bg:#f6f8fa;--card:#fff;--border:#d0d7de;--text:#1f2328;--muted:#656d76;
--danger:#cf222e;--warn:#bc4c00;--ok:#1a7f37;--accent:#0969da;}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);
font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;line-height:1.5}
.wrap{max-width:1120px;margin:0 auto;padding:36px 24px 64px}
header{margin-bottom:22px}
h1{font-size:23px;margin:0 0 8px;letter-spacing:.3px}
.sub{color:var(--muted);font-size:13px}
.badge{display:inline-block;padding:3px 11px;border-radius:999px;font-size:12px;font-weight:600}
.badge.danger{background:#ffebe9;color:var(--danger)}
.badge.ok{background:#dafbe1;color:var(--ok)}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;margin:20px 0}
.card{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px 16px}
.card .k{color:var(--muted);font-size:12px}
.card .v{font-size:23px;font-weight:700;margin-top:4px}
section{background:var(--card);border:1px solid var(--border);border-radius:10px;
padding:18px 20px;margin-bottom:18px}
h2{font-size:15px;margin:0 0 14px}
h3{font-size:14px;margin:18px 0 10px;color:var(--muted)}
table{width:100%;border-collapse:collapse;font-size:13px}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid #eaeef2;vertical-align:top}
th{color:var(--muted);font-weight:600;font-size:12px;background:#f6f8fa}
tr:last-child td{border-bottom:none}
td.mono{font-family:Consolas,"Courier New",monospace;white-space:nowrap}
td.center{text-align:center}
.danger{color:var(--danger)}
.muted{color:var(--muted)}
.num{text-align:right;color:var(--muted)}
.bar{height:8px;border-radius:4px;background:#eaeef2;overflow:hidden}
.bar>i{display:block;height:100%;background:var(--accent)}
.bar-row{display:grid;grid-template-columns:96px 1fr 40px;gap:10px;align-items:center;
margin-bottom:8px;font-size:13px}
details summary{cursor:pointer;color:var(--accent);font-size:13px;padding:4px 0}
.empty{color:var(--muted);font-size:13px;margin:6px 0}
footer{color:var(--muted);font-size:12px;text-align:center;margin-top:28px}
@media print{body{background:#fff}section{break-inside:avoid}}
"""


def render_html(reports: list[dict], tool_version: str) -> str:
    """生成自包含 HTML 报告. reports 为单份或多份 (scan-dir) 扫描结果."""
    multi = len(reports) > 1
    generated = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    all_danger: list[tuple[str, dict]] = []
    total_calls = 0
    total_insns = 0
    by_cwe: Counter = Counter()
    for rep in reports:
        path = rep.get("path") or "?"
        for c in rep.get("calls") or []:
            total_calls += 1
        total_insns += rep.get("instruction_count") or 0
        for c in rep.get("dangerous") or []:
            all_danger.append((path, c))
            by_cwe[c.get("cwe") or "unknown"] += 1

    # ── 标题与摘要卡 ──
    if multi:
        title = f"固件目录扫描报告（{len(reports)} 个文件）"
        sub = f"根目录: {_e(reports[0].get('path', ''))} 等"
    else:
        rep0 = reports[0] if reports else {}
        name = Path(str(rep0.get("path", "?"))).name
        title = f"扫描报告 — {_e(name)}"
        sub = (f"{_e(rep0.get('e_type', ''))} · {_e(rep0.get('arch', ''))}/"
               f"{_e(rep0.get('bits', ''))}位 · 入口 {_e(rep0.get('entry', ''))}")

    cards = _cards([
        ("危险调用", str(len(all_danger))),
        ("调用总数", str(total_calls)),
        ("指令总数", f"{total_insns:,}"),
        ("CWE 种类", str(len(by_cwe))),
        ("文件数", str(len(reports))),
    ])

    # ── 危险调用区 ──
    if multi:
        danger_html = []
        for rep in reports:
            path = rep.get("path") or "?"
            items = rep.get("dangerous") or []
            if not items:
                continue
            danger_html.append(
                f'<h3 class="mono">{_e(path)} · {len(items)} 处</h3>'
                + _danger_table(items)
            )
        danger_section = "".join(danger_html) or '<p class="empty">未发现危险调用</p>'
    else:
        danger_section = _danger_table([c for _, c in all_danger])

    # ── 全部调用区 (单文件才展开; 多文件只给数量) ──
    if multi:
        all_calls_section = ""
    else:
        calls = (reports[0].get("calls") or []) if reports else []
        all_calls_section = (
            "<section><details><summary>全部调用（{} 条）</summary>{}</details></section>"
            .format(len(calls), _all_calls_table(calls))
        )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Dilipa 扫描报告</title>
<style>{_CSS}</style>
</head>
<body>
<div class="wrap">
  <header>
    <h1>{title}</h1>
    <div class="sub">{sub}</div>
    <div style="margin-top:10px">{_badge(len(all_danger))}
      <span class="sub" style="margin-left:10px">生成时间 {generated}</span></div>
  </header>
  {cards}
  <section>
    <h2>CWE 分布</h2>
    {_cwe_bars(dict(by_cwe.most_common()))}
  </section>
  <section>
    <h2>危险调用</h2>
    {danger_section}
  </section>
  {all_calls_section}
  <footer>Dilipa v{_e(tool_version)} · 生成于 {generated} · 结果仅供安全评估参考</footer>
</div>
</body>
</html>
"""
