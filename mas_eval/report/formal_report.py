"""正式评测报告生成（里程碑 1）。

基于多 run 聚合结果（scoring.multirun.aggregate_runs 的输出）+ 取数矩阵
manifest 元数据，生成结构化正式报告 report_formal.md：

  1. 评测概要        —— 被测对象、可观测性级别、裁判配置、报告日期
  2. 执行摘要        —— 自动生成的关键发现
  3. 指标得分        —— 各产品 mean±std / n / coverage
  4. 分任务明细      —— 每任务每指标的均值与 run 数
  5. 层级汇总        —— 三层 mean±std
  6. 雷达图          —— 各产品均值叠加（零依赖内嵌 SVG）
  7. 裁判校准（κ）   —— 有 out/kappa/kappa.md 则引用，否则显式占位
  8. 数据与存证      —— 引用取数矩阵 manifest 与存证目录规范
  9. 局限性说明
 10. 标准预研建议
"""
from __future__ import annotations

import json
from pathlib import Path

from ..scoring.aggregator import LAYERS
from .gen_report import _METRIC_DESC, _radar_svg

_LAYER_CN = {
    "architecture": "架构与通信层",
    "coordination": "协同与编排层",
    "trustworthy": "成效与可信层",
}

_LAYER_COLOR = {
    "PCS": "#0F6E56", "SIS": "#0F6E56", "LCS": "#0F6E56", "TCK": "#0F6E56",
    "TDR": "#185FA5", "CRE": "#185FA5", "CSG": "#185FA5",
    "ETS": "#854F0B", "SCS": "#854F0B", "CARD_SIG": "#854F0B",
}

_AXIS_ORDER = ["PCS", "SIS", "TDR", "CRE", "CSG", "ETS", "SCS", "LCS", "TCK", "CARD_SIG"]

# 各产品雷达图叠加色
_PRODUCT_COLORS = ["#0F6E56", "#185FA5", "#854F0B", "#7A3E9D", "#B03A2E"]


def _fmt_ms(entry: dict) -> str:
    """mean±std 格式化；单次运行显式标注。"""
    if entry["n"] <= 1:
        return f"{entry['mean']:.2f}（单次运行）"
    return f"{entry['mean']:.2f} ± {entry['std']:.2f}"


def _coverage_note(entry: dict) -> str:
    cov = entry.get("coverage", 1.0)
    if cov >= 0.999:
        return "全量"
    return f"部分覆盖 {cov:.0%}"


def _multi_radar_svg(products: dict) -> str:
    """多产品均值雷达叠加图：每产品一条折线，未评测轴共用虚化标注。"""
    # 收集全部出现过的轴 + 各产品未评测集合（交集才标虚化）
    all_codes = [c for c in _AXIS_ORDER
                 if any(c in p["metrics"] for p in products.values())]
    if not all_codes:
        return "（无指标数据）"

    not_eval_common = set()
    for c in _AXIS_ORDER:
        if c not in all_codes:
            continue
        if all(c not in p["metrics"] for p in products.values()):
            not_eval_common.add(c)
    axes = [c for c in all_codes if c not in not_eval_common] or all_codes

    import math
    W = H = 380
    cx = cy = W / 2
    R = 120
    n = len(axes)

    def pt(i: int, r: float) -> tuple[float, float]:
        ang = -math.pi / 2 + 2 * math.pi * i / n
        return cx + r * math.cos(ang), cy + r * math.sin(ang)

    parts = [
        f'<svg viewBox="0 0 {W} {H}" width="360" xmlns="http://www.w3.org/2000/svg" '
        'role="img" aria-label="多产品七指标雷达叠加图">',
        '<rect width="100%" height="100%" fill="#FFFFFF"/>',
    ]
    for grid in (25, 50, 75, 100):
        ring = " ".join(f"{x:.1f},{y:.1f}" for x, y in
                        (pt(i, R * grid / 100) for i in range(n)))
        parts.append(f'<polygon points="{ring}" fill="none" '
                     'stroke="#D3D1C7" stroke-width="0.5"/>')
    for i in range(n):
        x, y = pt(i, R)
        parts.append(f'<line x1="{cx}" y1="{cy}" x2="{x:.1f}" y2="{y:.1f}" '
                     'stroke="#D3D1C7" stroke-width="0.5"/>')

    legend = []
    for idx, (name, p) in enumerate(products.items()):
        color = _PRODUCT_COLORS[idx % len(_PRODUCT_COLORS)]
        poly = []
        for i, code in enumerate(axes):
            m = p["metrics"].get(code)
            if not m:
                continue
            x, y = pt(i, R * m["mean"] / 100)
            poly.append(f"{x:.1f},{y:.1f}")
        if poly:
            parts.append(f'<polygon points="{" ".join(poly)}" fill="none" '
                         f'stroke="{color}" stroke-width="1.5" '
                         'stroke-dasharray="0" opacity="0.9"/>')
        legend.append((name, color))

    for i, code in enumerate(axes):
        lx, ly = pt(i, R + 22)
        anchor = "middle" if abs(lx - cx) < 10 else ("start" if lx > cx else "end")
        parts.append(f'<text x="{lx:.1f}" y="{ly:.1f}" text-anchor="{anchor}" '
                     f'font-size="12" fill="{_LAYER_COLOR.get(code, "#444")}">{code}</text>')

    # 图例
    for k, (name, color) in enumerate(legend):
        lx = 12
        ly = 16 + k * 16
        parts.append(f'<rect x="{lx}" y="{ly - 9}" width="10" height="3" fill="{color}"/>')
        parts.append(f'<text x="{lx + 16}" y="{ly}" font-size="11" fill="#444">{name}</text>')

    parts.append("</svg>")
    return "\n".join(parts)


def _kappa_section(kappa_path: str | Path | None) -> list[str]:
    lines = ["## 7. 裁判校准（κ）", ""]
    if kappa_path and Path(kappa_path).exists():
        try:
            text = Path(kappa_path).read_text(encoding="utf-8")
        except OSError:
            text = ""
        # 提取关键行：κ/QWK/MAE/一致率 关键词行 + 表格行（含数字的数据行）
        key_lines = [ln.strip() for ln in text.splitlines()
                     if ln.strip() and (
                         any(k in ln.lower() for k in ("κ", "kappa", "qwk", "mae", "一致率"))
                         or (ln.strip().startswith("|") and any(ch.isdigit() for ch in ln))
                     )]
        if key_lines:
            lines += ["裁判与专家标注的一致性校准结果（摘自锚定实验）：", ""]
            lines += key_lines[:20]
            lines += ["", f"完整校准数据见 `{kappa_path}`。", ""]
            return lines
    lines += [
        "> **[待完成]** κ 锚定校准尚未在真实裁判上执行。本版报告的 TDR 分数",
        "> 基于 rubric 规则裁判或未经校准的 API 裁判，置信等级记为 B 级。",
        "> 校准完成后本节将填入 Cohen's κ / 二次加权 κ / MAE 与分歧明细",
        f"> （锚定实验脚本：`experiments/anchor_kappa.py`，预期输出 `{kappa_path or 'out/kappa/kappa.md'}`）。",
        "",
    ]
    return lines


def write_formal_report(agg: dict, meta: dict, path: str | Path,
                        kappa_path: str | Path | None = None) -> None:
    """生成交付级正式报告。

    meta 建议字段（均可缺省）：
      title, date, judge_desc, manifest_path, evidence_root, notes
    """
    products = agg.get("products", {})
    lines: list[str] = []

    # ---------- 1. 评测概要 ----------
    lines += [
        f"# {meta.get('title', 'MAS-Eval 正式评测报告')}",
        "",
        "## 1. 评测概要",
        "",
        f"- 报告日期: {meta.get('date', '')}",
        f"- 评测框架: MAS-Eval v0.1（三层七指标，0–100 连续分）",
        f"- 裁判配置: {meta.get('judge_desc', '未记录')}",
        f"- 取数矩阵: `{meta.get('manifest_path', 'records/collection_manifest.yaml')}`",
        f"- 存证规范: `docs/存证规范.md`（evidence 目录）",
        f"- 总计: {agg.get('total_products', 0)} 个被测对象 × "
        f"{agg.get('total_runs', 0)} 份单 run 评测结果",
        "",
        "### 被测对象",
        "",
        "| 产品 | 可观测性 | 任务数 | run 数 | 未评测指标 |",
        "|---|---|---|---|---|",
    ]
    for name, p in products.items():
        ne = ", ".join(p["not_evaluated"]) or "—"
        lines.append(f"| {name} | {p['observability'] or '—'} | "
                     f"{p['n_tasks']} | {p['n_runs']} | {ne} |")
    lines.append("")

    # ---------- 2. 执行摘要 ----------
    lines += ["## 2. 执行摘要", ""]
    if products:
        best_layer, best_val, best_prod = None, -1.0, ""
        worst_metric, worst_val, worst_prod = None, 101.0, ""
        for name, p in products.items():
            for layer, entry in p["layers"].items():
                if entry["mean"] > best_val:
                    best_layer, best_val, best_prod = layer, entry["mean"], name
            for code, entry in p["metrics"].items():
                if entry["mean"] < worst_val:
                    worst_metric, worst_val, worst_prod = code, entry["mean"], name
        if best_layer:
            lines.append(f"- 表现最好的层：**{_LAYER_CN.get(best_layer, best_layer)}**"
                         f"（{best_prod}，均值 {best_val:.2f}）。")
        if worst_metric:
            lines.append(f"- 最薄弱指标：**{worst_metric}**（{worst_prod}，"
                         f"均值 {worst_val:.2f}）——{_METRIC_DESC.get(worst_metric, '')}。")
        # 未评测提示
        for name, p in products.items():
            if p["not_evaluated"]:
                lines.append(f"- {name} 未覆盖指标：{', '.join(p['not_evaluated'])}"
                             "（可观测性限制，报告中记为未评测而非低分）。")
        single_run = [name for name, p in products.items()
                      if any(m["n"] <= 1 for m in p["metrics"].values())]
        if single_run:
            lines.append(f"- 注意：{', '.join(single_run)} 存在单次运行指标，"
                         "置信等级低于多 run 统计项。")
    else:
        lines.append("（暂无评测数据——请先按取数矩阵完成采集与单 run 评测。）")
    lines.append("")

    # ---------- 3. 指标得分 ----------
    lines += [
        "## 3. 指标得分（多 run 汇总）",
        "",
    ]
    for name, p in products.items():
        lines += [f"### {name}（可观测性 {p['observability'] or '—'}）", "",
                  "| 指标 | 名称 | 均值 ± 标准差 | n | 覆盖 | 说明 |",
                  "|---|---|---|---|---|---|"]
        for code in _AXIS_ORDER:
            entry = p["metrics"].get(code)
            if not entry:
                continue
            lines.append(f"| {code} | {_METRIC_DESC.get(code, '')} | "
                         f"{_fmt_ms(entry)} | {entry['n']} | "
                         f"{_coverage_note(entry)} | |")
        lines.append("")

    # ---------- 4. 分任务明细 ----------
    lines += ["## 4. 分任务明细", ""]
    for name, p in products.items():
        lines += [f"### {name}", "",
                  "| 任务 | run 数 | " + " | ".join(
                      c for c in _AXIS_ORDER if c in p["metrics"]) + " |",
                  "|---|---| " + " | ".join("---" for _ in p["metrics"]) + " |"]
        for tid, entry in sorted(p["per_task"].items()):
            cells = [f"{entry['scores'][c]:.2f}" if c in entry["scores"] else "—"
                     for c in _AXIS_ORDER if c in p["metrics"]]
            lines.append(f"| {tid} | {entry['n_runs']} | " + " | ".join(cells) + " |")
        lines.append("")

    # ---------- 5. 层级汇总 ----------
    lines += ["## 5. 层级汇总", "",
              "| 产品 | " + " | ".join(_LAYER_CN[l] for l in LAYERS) + " |",
              "|---| " + " | ".join("---" for _ in LAYERS) + " |"]
    for name, p in products.items():
        cells = []
        for layer in LAYERS:
            entry = p["layers"].get(layer)
            cells.append(_fmt_ms(entry) if entry else "未评测")
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    lines.append("")

    # ---------- 6. 雷达图 ----------
    lines += ["## 6. 雷达图（各产品均值叠加）", "", _multi_radar_svg(products), ""]
    lines += [
        "<details><summary>雷达图数据（JSON）</summary>", "",
        "```json",
        json.dumps({name: {c: p["metrics"][c]["mean"] for c in p["metrics"]}
                    for name, p in products.items()}, ensure_ascii=False),
        "```", "", "</details>", "",
    ]

    # ---------- 7. κ 校准 ----------
    lines += _kappa_section(kappa_path)

    # ---------- 8. 数据与存证 ----------
    lines += [
        "## 8. 数据与存证", "",
        f"- 取数矩阵 manifest：`{meta.get('manifest_path', 'records/collection_manifest.yaml')}`"
        "（每条 run 的采集状态、record 路径、存证目录）",
        f"- 存证根目录：`{meta.get('evidence_root', 'evidence/')}`"
        "（截图/录屏按 `docs/存证规范.md` 归档）",
        "- 采集进度检查命令：`python scripts/collection_status.py`",
        "",
    ]

    # ---------- 9. 局限性 ----------
    lines += [
        "## 9. 局限性说明", "",
        "- M3 TDR 在 L1 可观测性下为**近似评测**（基于界面可见步骤），低于 L2 全量日志的置信等级。",
        "- 黑盒产品无法获取内部消息流时，M1 PCS / M2 SIS 记为未评测，不参与均值。",
        "- CSG 依赖单智能体基线准确率，基线取数条件在分任务明细中可能不完全一致。",
        "- 单次运行（n=1）的指标无方差信息，不应用于跨产品的强结论。",
        "- LLM Judge 为外部模型，其打分稳定性以 κ 校准章节的结论为准（未校准时按 B 级置信处理）。",
        "",
    ]

    # ---------- 10. 标准预研建议 ----------
    lines += ["## 10. 标准预研建议", ""]
    suggestions_written = False
    for name, p in products.items():
        for code, entry in sorted(p["metrics"].items(), key=lambda kv: kv[1]["mean"]):
            if entry["mean"] < 60 and entry["n"] >= 2:
                lines.append(f"- **{name} / {code}** 均值偏低（{entry['mean']:.1f}，"
                             f"n={entry['n']}），建议优先改进：{_METRIC_DESC.get(code, '')}。")
                suggestions_written = True
    if not suggestions_written:
        lines.append("- 各产品核心指标（多 run 项）均达到 60 分以上，"
                     "可进入下一轮标准符合性验证（对照 a2a-tck 兼容性要求）。")
    lines += [
        "",
        "---",
        "",
        "*本报告由 MAS-Eval 自动生成；报告框架与指标体系设计说明将收录进评测体系白皮书。*",
        "",
    ]

    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
