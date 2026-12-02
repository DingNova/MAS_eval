"""Scoring Engine：汇总 7 个指标，输出 0-100 分及三层汇总。"""
from __future__ import annotations

from ..models import MetricScore, clamp100

LAYERS: dict[str, list[str]] = {
    "architecture": ["PCS", "SIS"],
    "coordination": ["TDR", "CRE", "CSG"],
    "trustworthy": ["ETS", "SCS"],
}

ALL_CODES: list[str] = [c for codes in LAYERS.values() for c in codes]

# 协议级扩展指标（可选启用，不计入普通 run 的 not_evaluated）
PROTOCOL_EXTRA_CODES: list[str] = ["LCS", "TCK", "CARD_SIG"]
PROTOCOL_LAYER_MAP: dict[str, str] = {
    "LCS": "architecture",
    "TCK": "architecture",
    "CARD_SIG": "trustworthy",
}


def aggregate(task_id: str, scores: list[MetricScore]) -> dict:
    score_map = {s.code: clamp100(s.value) for s in scores}
    layer_summary = {}
    for layer, codes in LAYERS.items():
        extra = [c for c, l in PROTOCOL_LAYER_MAP.items() if l == layer and c in score_map]
        vals = [score_map[c] for c in [*codes, *extra] if c in score_map]
        layer_summary[layer] = round(sum(vals) / len(vals), 2) if vals else None
    return {
        "task_id": task_id,
        "scores": {k: round(v, 2) for k, v in score_map.items()},
        "not_evaluated": [c for c in ALL_CODES if c not in score_map],
        "layer_summary": layer_summary,
    }
