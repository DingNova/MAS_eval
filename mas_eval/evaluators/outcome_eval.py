"""M6. End-to-End Task Success Rate (ETS)。

定义：最终交付物通过功能/规则测试用例的比例。
公式：ETS = (通过测试用例数 / 总用例数) * 100

测试用例类型（tasks.yaml 中定义）：
  exact   — 归一化后精确匹配
  contains— 包含任一期望子串
  regex   — 正则匹配
"""
from __future__ import annotations

import re
import string

from ..models import MetricScore, TaskBenchmark, TestCase, Trace, clamp100


def _normalize(text: str) -> str:
    text = text.lower().strip()
    text = text.translate(str.maketrans("", "", string.punctuation))
    return re.sub(r"\s+", " ", text)


def run_test_case(case: TestCase, output: str) -> bool:
    if case.type == "exact":
        return _normalize(output) == _normalize(str(case.expected))
    if case.type == "contains":
        expected = case.expected if isinstance(case.expected, list) else [case.expected]
        return any(str(e).lower() in output.lower() for e in expected)
    if case.type == "regex":
        return re.search(str(case.expected), output) is not None
    raise ValueError(f"未知测试用例类型: {case.type}")


class OutcomeEvaluator:
    code = "ETS"
    name = "End-to-End Task Success Rate"

    async def evaluate(self, trace: Trace, tasks: TaskBenchmark) -> MetricScore:
        total = len(tasks.test_cases)
        if total == 0:
            return MetricScore(
                code=self.code, name=self.name, value=0.0,
                details={"total": 0, "passed": 0, "note": "no test cases"},
            )
        results = {c.id: run_test_case(c, trace.final_output) for c in tasks.test_cases}
        passed = sum(results.values())
        return MetricScore(
            code=self.code,
            name=self.name,
            value=clamp100(passed / total * 100),
            details={"total": total, "passed": passed, "per_case": results},
        )
