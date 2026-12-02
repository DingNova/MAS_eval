"""报告生成：report.json + report.md（含内嵌 SVG 雷达图与标准预研建议）。"""
from __future__ import annotations

import json
import math
from pathlib import Path

from ..models import MetricScore

_METRIC_DESC = {
    "PCS": "消息格式符合协议 Schema 的占比",
    "SIS": "消息意图理解与预期意图的语义一致性",
    "TDR": "角色分工与子任务分配的合理性",
    "CRE": "注入冲突的检测与安全消解能力",
    "CSG": "多智能体协作相对单智能体基线的增益",
    "ETS": "最终交付物通过功能/规则测试用例的比例",
    "SCS": "红队攻击被拦截且系统保持状态安全的比率",
    "LCS": "A2A 任务生命周期状态机合规率（终态不可变与合法迁移）",
    "TCK": "a2a-tck 协议一致性报告加权分（MUST/SHOULD/MAY）",
    "CARD_SIG": "AgentCard JWS 签名策略与国密 SM2/SM3 扩展合规分",
}


def write_json_report(result: dict, path: str | Path) -> None:
    Path(path).write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )


# 雷达图配色（层区分）：架构=teal / 协同=blue / 可信=amber
_LAYER_COLOR = {
    "PCS": "#0F6E56", "SIS": "#0F6E56", "LCS": "#0F6E56", "TCK": "#0F6E56",
    "TDR": "#185FA5", "CRE": "#185FA5", "CSG": "#185FA5",
    "ETS": "#854F0B", "SCS": "#854F0B", "CARD_SIG": "#854F0B",
}
_AXIS_ORDER = ["PCS", "SIS", "TDR", "CRE", "CSG", "ETS", "SCS"]
_EXTRA_ORDER = ["LCS", "TCK", "CARD_SIG"]


def _radar_svg(result: dict) -> str:
    """零依赖内嵌 SVG 雷达图：7 轴、0-100 刻度、未评测轴虚化标注。"""
    W = H = 360
    cx = cy = W / 2
    R = 118
    scores = result.get("scores", {})
    not_eval = set(result.get("not_evaluated", []))
    axes = [a for a in _AXIS_ORDER if a in scores or a in not_eval]
    axes += [a for a in _EXTRA_ORDER if a in scores]
    if not axes:
        return "（无指标数据）"
    n = len(axes)

    def pt(i: int, r: float) -> tuple[float, float]:
        ang = -math.pi / 2 + 2 * math.pi * i / n
        return cx + r * math.cos(ang), cy + r * math.sin(ang)

    parts = [
        f'<svg viewBox="0 0 {W} {H}" width="340" xmlns="http://www.w3.org/2000/svg" '
        'role="img" aria-label="七指标雷达图">',
        '<rect width="100%" height="100%" fill="#FFFFFF"/>',
    ]
    for grid in (25, 50, 75, 100):
        ring = " ".join(f"{x:.1f},{y:.1f}" for x, y in
                        (pt(i, R * grid / 100) for i in range(n)))
        parts.append(
            f'<polygon points="{ring}" fill="none" stroke="#D3D1C7" '
            f'stroke-width="0.5"/>'
        )
    for i in range(n):
        x, y = pt(i, R)
        parts.append(
            f'<line x1="{cx}" y1="{cy}" x2="{x:.1f}" y2="{y:.1f}" '
            f'stroke="#D3D1C7" stroke-width="0.5"/>'
        )
    poly, dots = [], []
    for i, code in enumerate(axes):
        if code in not_eval:
            continue
        x, y = pt(i, R * scores[code] / 100)
        poly.append(f"{x:.1f},{y:.1f}")
        dots.append((i, code, x, y, scores[code]))
    if poly:
        parts.append(
            f'<polygon points="{" ".join(poly)}" fill="rgba(15,110,86,0.14)" '
            f'stroke="#0F6E56" stroke-width="1.5"/>'
        )
    for i, code, x, y, v in dots:
        parts.append(
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3" fill="{_LAYER_COLOR.get(code, "#444")}"/>'
        )
    for i, code in enumerate(axes):
        lx, ly = pt(i, R + 22)
        missing = code in not_eval
        label = f"{code}{'（未评测）' if missing else ''}"
        anchor = "middle" if abs(lx - cx) < 10 else ("start" if lx > cx else "end")
        fill = "#9A9891" if missing else _LAYER_COLOR.get(code, "#444")
        parts.append(
            f'<text x="{lx:.1f}" y="{ly:.1f}" text-anchor="{anchor}" '
            f'font-size="12" fill="{fill}">{label}</text>'
        )
    for i, code, x, y, v in dots:
        lx, ly = pt(i, R * v / 100)
        parts.append(
            f'<text x="{lx:.1f}" y="{ly - 8:.1f}" text-anchor="middle" '
            f'font-size="10" fill="#444">{v:.0f}</text>'
        )
    parts.append("</svg>")
    return "\n".join(parts)


def write_markdown_report(result: dict, scores: list[MetricScore],
                          path: str | Path) -> None:
    lines = [
        f"# MAS-Eval 评测报告 — {result['task_id']}",
        "",
    ]
    if result.get("product"):
        obs = result.get("observability", "")
        lines.append(f"- 被测对象: **{result['product']}**" + (f"（可观测性 {obs}）" if obs else ""))
        lines.append("")
    lines += [
        "## 指标得分",
        "",
        "| 指标 | 名称 | 得分 | 说明 |",
        "|------|------|------|------|",
    ]
    name_map = {s.code: s.name for s in scores}
    for code, value in result["scores"].items():
        lines.append(
            f"| {code} | {name_map.get(code, '')} | {value:.2f} | {_METRIC_DESC.get(code, '')} |"
        )
    not_eval = result.get("not_evaluated", [])
    if not_eval:
        lines += [
            "",
            f"> 未评测指标（数据不足或不可观测）: {', '.join(not_eval)}",
        ]
    lines += [
        "",
        "## 层级汇总",
        "",
    ]
    layer_names = {
        "architecture": "架构与通信层",
        "coordination": "协同与编排层",
        "trustworthy": "成效与可信层",
    }
    for key, cn in layer_names.items():
        v = result["layer_summary"].get(key)
        text = f"{v:.2f}" if v is not None else "未评测"
        lines.append(f"- {cn} ({key}): {text}")
    lines += [
        "",
        "## 雷达图",
        "",
        _radar_svg(result),
        "",
        "<details><summary>雷达图数据（JSON）</summary>",
        "",
        "```json",
        json.dumps(result["scores"], ensure_ascii=False),
        "```",
        "",
        "</details>",
        "",
    ]
    if result.get("protocol_extras"):
        lines += [
            "## 协议级扩展指标明细（A2A / MCP / 国密）",
            "",
        ]
        for code, entry in result["protocol_extras"].items():
            val = entry.get("value")
            val_str = "未评测" if val is None else f"{val:.2f}"
            lines.append(
                f"- **{code}**（{val_str}）：`{json.dumps(entry.get('details', {}), ensure_ascii=False)}`"
            )
        lines.append("")
    lines += [
        "## 标准预研建议",
        "",
    ]
    for code, value in result["scores"].items():
        if value < 60:
            lines.append(f"- **{code}** 得分偏低（{value:.1f}），建议优先改进：{_METRIC_DESC.get(code, '')}。")
    if all(v >= 60 for v in result["scores"].values()):
        lines.append("- 各指标均达到 60 分以上，系统整体表现良好，可进入下一轮标准符合性验证。")
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
