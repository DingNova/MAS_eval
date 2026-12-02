"""多 run 聚合：跨任务、跨重复运行的指标统计（均值 ± 样本标准差）。

输入为若干份单 run 结果（即 report.json 的内容，含 task_id / product /
observability / scores / not_evaluated / layer_summary），按被测产品分组，
输出正式评测报告所需的汇总结构：

- 每指标：mean / std / n（有分数的 run 数）/ coverage（n / 总 run 数）
- 每层：mean / std / n
- 分任务明细：task_id -> 各指标分数与 run 数

统计口径：
- 某指标在某 run 未评测（not_evaluated）时不计入该指标的 mean/std，
  只影响 coverage；coverage < 1.0 时报告会显式标注部分覆盖。
- std 使用样本标准差（n-1）；n == 1 时 std = 0.0 并在报告中标注"单次运行"。
"""
from __future__ import annotations

import math
from collections import defaultdict

from .aggregator import ALL_CODES, LAYERS, PROTOCOL_EXTRA_CODES


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs)


def _std(xs: list[float]) -> float:
    if len(xs) < 2:
        return 0.0
    m = _mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def _r2(v: float) -> float:
    return round(v, 2)


def aggregate_runs(results: list[dict]) -> dict:
    """把多份单 run 结果聚合为按产品分组的统计结构。"""
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in results:
        groups[r.get("product") or "unknown"].append(r)

    products: dict[str, dict] = {}
    for product, runs in groups.items():
        n_total = len(runs)

        # ---- 每指标统计（只计已评测的 run；包含已启用的协议级扩展指标） ----
        metrics: dict[str, dict] = {}
        for code in [*ALL_CODES, *PROTOCOL_EXTRA_CODES]:
            vals = [r["scores"][code] for r in runs
                    if code in r.get("scores", {})]
            if not vals:
                continue
            metrics[code] = {
                "mean": _r2(_mean(vals)),
                "std": _r2(_std(vals)),
                "n": len(vals),
                "coverage": round(len(vals) / n_total, 2),
            }

        # ---- 每层统计（层均值跨任务取 mean±std） ----
        layers: dict[str, dict] = {}
        for layer, codes in LAYERS.items():
            vals = [r["layer_summary"][layer] for r in runs
                    if r.get("layer_summary", {}).get(layer) is not None]
            if not vals:
                continue
            layers[layer] = {
                "mean": _r2(_mean(vals)),
                "std": _r2(_std(vals)),
                "n": len(vals),
                "coverage": round(len(vals) / n_total, 2),
            }

        # ---- 分任务明细 ----
        per_task: dict[str, dict] = {}
        for r in runs:
            tid = r.get("task_id", "?")
            entry = per_task.setdefault(
                tid, {"n_runs": 0, "scores": defaultdict(list)})
            entry["n_runs"] += 1
            for code, v in r.get("scores", {}).items():
                entry["scores"][code].append(v)
        per_task_out: dict[str, dict] = {}
        for tid, entry in per_task.items():
            per_task_out[tid] = {
                "n_runs": entry["n_runs"],
                "scores": {code: _r2(_mean(vs)) for code, vs in entry["scores"].items()},
            }

        # 未评测指标 = 任何 run 中都未出现的指标
        evaluated: set[str] = set()
        for r in runs:
            evaluated |= set(r.get("scores", {}).keys())
        not_evaluated = [c for c in ALL_CODES if c not in evaluated]

        obs_levels = sorted({r.get("observability", "") for r in runs if r.get("observability")})
        products[product] = {
            "observability": "/".join(obs_levels) if obs_levels else "",
            "n_runs": n_total,
            "n_tasks": len(per_task_out),
            "metrics": metrics,
            "layers": layers,
            "per_task": per_task_out,
            "not_evaluated": not_evaluated,
        }

    return {
        "products": products,
        "total_runs": len(results),
        "total_products": len(products),
    }
