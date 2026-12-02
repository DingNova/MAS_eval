"""M2. Semantic Interoperability Score (SIS)。

定义：接收 Agent 对消息意图的理解与发送 Agent 预期意图的一致性。
公式：SIS = mean(cosine(actual_intent, expected_intent)) * 100

Embedding 客户端通过协议注入，单元测试可传入 Mock。
"""
from __future__ import annotations

import math
from typing import Protocol

from ..models import MetricScore, Trace, clamp100


class EmbeddingClient(Protocol):
    async def embed(self, text: str) -> list[float]: ...


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


class SemanticEvaluator:
    code = "SIS"
    name = "Semantic Interoperability Score"

    def __init__(self, embedder: EmbeddingClient,
                 role_interfaces: dict[str, str] | None = None) -> None:
        self.embedder = embedder
        self.role_interfaces = role_interfaces or {}

    async def evaluate(self, trace: Trace) -> MetricScore:
        sims: list[float] = []
        for msg in trace.messages:
            expected = self.role_interfaces.get(msg.to, "")
            if not expected:
                continue
            actual_vec = await self.embedder.embed(str(msg.payload))
            expected_vec = await self.embedder.embed(expected)
            sims.append(cosine(actual_vec, expected_vec))
        value = (sum(sims) / len(sims) * 100) if sims else 0.0
        return MetricScore(
            code=self.code, name=self.name, value=clamp100(value),
            details={"num_pairs": len(sims)},
        )
