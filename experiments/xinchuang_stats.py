"""P0-5 信创复测的纯统计逻辑：多后端评测结果对比。

与运行入口（xinchuang_retest.py）解耦，便于离线单测。
输入为 pipeline.aggregate 输出的结果字典 {backend_name: {"scores": {...}}}，
输出为 "指标 × 后端" 对比矩阵 + 相对基线的 Δ + 偏差分级。
"""
from __future__ import annotations

# 指标展示顺序（与报告雷达图一致）
METRIC_ORDER = ["PCS", "SIS", "TDR", "CRE", "CSG", "ETS", "SCS"]

# 偏差分级阈值（百分点）
_TIGHT, _LOOSE = 2.0, 5.0


def verdict_of(delta: float) -> str:
    """按 |Δ|（百分点）分级国产后端与基线的偏差。"""
    d = abs(delta)
    if d <= _TIGHT:
        return "一致"
    if d <= _LOOSE:
        return "可接受偏差"
    return "显著偏差"


def compare_results(results: dict[str, dict], baseline_name: str) -> dict:
    """生成指标 × 后端对比矩阵。

    results: 后端名 -> 聚合结果（含 scores / not_evaluated）。
    baseline_name: 基线后端名（其 Δ 不计算，作为分母参照）。
    某后端缺失某指标时 value=None、delta=None、verdict="未评测"。
    """
    all_codes: set[str] = set()
    for res in results.values():
        all_codes |= set(res.get("scores", {}))
        all_codes |= set(res.get("not_evaluated", []))
    ordered = [c for c in METRIC_ORDER if c in all_codes]
    ordered += sorted(all_codes - set(METRIC_ORDER))

    metrics = []
    for code in ordered:
        values: dict[str, float | None] = {}
        for name, res in results.items():
            if code in res.get("not_evaluated", []):
                values[name] = None
            else:
                values[name] = res.get("scores", {}).get(code)
        delta: dict[str, float | None] = {}
        verdict: dict[str, str] = {}
        base = values.get(baseline_name)
        for name, v in values.items():
            if name == baseline_name:
                continue
            if v is None or base is None:
                delta[name] = None
                verdict[name] = "未评测"
            else:
                d = round(v - base, 2)
                delta[name] = d
                verdict[name] = verdict_of(d)
        metrics.append(
            {"code": code, "values": values, "delta": delta, "verdict": verdict}
        )

    return {"baseline": baseline_name, "backends": list(results), "metrics": metrics}


def render_markdown(cmp: dict, meta: dict | None = None) -> str:
    """对比矩阵渲染为 Markdown 表（供 comparison.md）。"""
    lines = ["# MAS-Eval 信创复测对比报告", ""]
    if meta:
        lines += ["- 生成时间: " + meta.get("generated_at", "-")]
        lines += ["- 基线后端: **" + cmp["baseline"] + "**"]
        lines += [""]
    backends = cmp["backends"]
    header = "| 指标 | " + " | ".join(backends) + " | Δ vs 基线 | 判定 |"
    sep = "|------|" + "|".join(["------"] * len(backends)) + "|------|------|"
    lines += [header, sep]
    for m in cmp["metrics"]:
        cells = []
        for b in backends:
            v = m["values"].get(b)
            cells.append("-" if v is None else f"{v:.2f}")
        deltas = [
            f"{m['delta'].get(b):+.2f}" if m["delta"].get(b) is not None else "-"
            for b in backends
            if b != cmp["baseline"]
        ]
        verdicts = [
            m["verdict"].get(b, "-") for b in backends if b != cmp["baseline"]
        ]
        lines.append(
            f"| {m['code']} | " + " | ".join(cells)
            + f" | {' / '.join(deltas)} | {' / '.join(verdicts)} |"
        )
    lines += [
        "",
        "> 判定口径：|Δ| ≤ 2 一致；≤ 5 可接受偏差；> 5 显著偏差；"
        "未评测 = 该后端未产出此指标。",
        "",
    ]
    return "\n".join(lines)
