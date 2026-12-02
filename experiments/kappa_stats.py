"""Judge 校准统计：分箱、Cohen's Kappa（含二次加权）、MAE。

纯标准库实现（不依赖 sklearn），供 experiments/anchor_kappa.py 与
tests/test_experiments.py 共用。
"""
from __future__ import annotations


# 五档分箱，与 TDR rubric 锚点对齐：失配<40 / 欠佳 / 合格 / 良好 / 优秀>=90
BAND_EDGES = (40.0, 60.0, 75.0, 90.0)
BAND_NAMES = ["<40", "40-59", "60-74", "75-89", ">=90"]


def bin_score(value: float) -> int:
    """0-100 分 -> 五档类别索引。"""
    for i, edge in enumerate(BAND_EDGES):
        if value < edge:
            return i
    return len(BAND_EDGES)


def cohen_kappa(a: list[int], b: list[int]) -> float:
    """无权 Cohen's Kappa，输入为同长度类别索引列表。"""
    if len(a) != len(b) or not a:
        raise ValueError("两组类别索引必须同长度且非空")
    n = len(a)
    k = max(max(a), max(b)) + 1
    po = sum(1 for x, y in zip(a, b) if x == y) / n
    pe = sum(
        (sum(1 for x in a if x == c) / n) * (sum(1 for y in b if y == c) / n)
        for c in range(k)
    )
    denom = 1.0 - pe
    return (po - pe) / denom if denom > 0 else 1.0


def quadratic_weighted_kappa(a: list[int], b: list[int]) -> float:
    """二次加权 Kappa（QWK），适用于有序档次（评级一致性）。"""
    if len(a) != len(b) or not a:
        raise ValueError("两组类别索引必须同长度且非空")
    n = len(a)
    k = max(max(a), max(b)) + 1
    num = den = 0.0
    for i in range(k):
        for j in range(k):
            w = (i - j) ** 2 / (k - 1) ** 2 if k > 1 else 0.0
            o = sum(1 for x, y in zip(a, b) if x == i and y == j) / n
            e = (sum(1 for x in a if x == i) / n) * (sum(1 for y in b if y == j) / n)
            num += w * o
            den += w * e
    return 1.0 - num / den if den > 0 else 1.0


def mae(a: list[float], b: list[float]) -> float:
    """平均绝对误差。"""
    if len(a) != len(b) or not a:
        raise ValueError("两组分数必须同长度且非空")
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)
