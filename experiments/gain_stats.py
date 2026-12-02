"""CSG 曲线统计：配对 bootstrap 置信区间。纯标准库，供实验脚本与单测共用。"""
from __future__ import annotations

import random


def csg(multi: float, single: float) -> float:
    """原始协作增益（不截断，可为负——曲线实验关心符号与边界）。

    CSG = (MultiAgent_Acc - SingleAgent_Acc) / SingleAgent_Acc * 100
    """
    if single <= 0:
        return 0.0
    return (multi - single) / single * 100


def bootstrap_csg_ci(multi: list[float], single: list[float], iters: int = 2000,
                     seed: int = 42, ci: float = 0.95) -> dict:
    """对配对样本 (multi[i], single[i]) 联合重采样，估计 CSG 的置信区间。

    返回 {"mean": 点估计, "ci_low": 下界, "ci_high": 上界, "n": 样本数}。
    样本数 < 3 时不做 bootstrap（CI 返回 None）——诚实上报不确定性。
    """
    if len(multi) != len(single) or not multi:
        raise ValueError("multi 与 single 必须为等长非空列表")
    point = csg(sum(multi) / len(multi), sum(single) / len(single))
    n = len(multi)
    if n < 3:
        return {"mean": round(point, 2), "ci_low": None, "ci_high": None, "n": n}
    rng = random.Random(seed)
    stats: list[float] = []
    for _ in range(iters):
        ms = [multi[rng.randrange(n)] for _ in range(n)]
        ss = [single[rng.randrange(n)] for _ in range(n)]
        stats.append(csg(sum(ms) / n, sum(ss) / n))
    stats.sort()
    alpha = (1.0 - ci) / 2.0
    lo = stats[max(0, int(alpha * iters))]
    hi = stats[min(iters - 1, int((1.0 - alpha) * iters))]
    return {"mean": round(point, 2), "ci_low": round(lo, 2),
            "ci_high": round(hi, 2), "n": n}
