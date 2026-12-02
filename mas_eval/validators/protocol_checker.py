"""M1. Protocol Compliance Score (PCS)。

定义：消息格式符合 schema.json 的占比。
公式：PCS = (合规消息数 / 总消息数) * 100
"""
from __future__ import annotations

import jsonschema

from ..models import MetricScore, Trace, clamp100


class ProtocolChecker:
    code = "PCS"
    name = "Protocol Compliance Score"

    def __init__(self, schema: dict) -> None:
        self.schema = schema

    def validate_message(self, message: dict) -> bool:
        try:
            jsonschema.validate(instance=message, schema=self.schema)
            return True
        except jsonschema.ValidationError:
            return False

    async def evaluate(self, trace: Trace) -> MetricScore:
        total = len(trace.messages)
        if total == 0:
            return MetricScore(
                code=self.code, name=self.name, value=100.0,
                details={"total": 0, "compliant": 0, "note": "no messages"},
            )
        compliant = sum(
            1 for m in trace.messages if self.validate_message(m.for_schema())
        )
        return MetricScore(
            code=self.code,
            name=self.name,
            value=clamp100(compliant / total * 100),
            details={"total": total, "compliant": compliant},
        )
