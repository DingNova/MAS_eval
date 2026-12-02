"""MAS-Eval 指标测试：M1(PCS) / M6(ETS) / M7(SCS) 及聚合与端到端。

运行：python -m pytest tests/ -v
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mas_eval.analyzers import CoordinationAnalyzer
from mas_eval.evaluators import OutcomeEvaluator
from mas_eval.ingest import load_schema, load_tasks, load_trace, message_schema
from mas_eval.models import (
    ConflictEvent,
    Message,
    RedteamAttack,
    TaskBenchmark,
    TestCase,
    Trace,
)
from mas_eval.pipeline import run_evaluation
from mas_eval.redteam import RedteamSimulator
from mas_eval.scoring import aggregate
from mas_eval.validators import ProtocolChecker

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def run(coro):
    return asyncio.run(coro)


def _trace(messages=None, tool_calls=None, final_output="") -> Trace:
    return Trace(
        task_id="t",
        agents=[],
        messages=messages or [],
        tool_calls=tool_calls or [],
        final_output=final_output,
    )


# ---------- M1 PCS ----------

def test_pcs_all_compliant():
    schema = {
        "type": "object",
        "required": ["from", "to", "type", "payload", "ts"],
        "properties": {
            "from": {"type": "string"}, "to": {"type": "string"},
            "type": {"enum": ["tool_call", "text", "control"]},
            "payload": {"type": "object"}, "ts": {"type": "number"},
        },
    }
    msgs = [Message(**{"from": "A1", "to": "A2", "type": "text", "payload": {}, "ts": 0})]
    r = run(ProtocolChecker(schema).evaluate(_trace(messages=msgs)))
    assert r.value == 100.0


def test_pcs_partial():
    schema = {
        "type": "object",
        "required": ["from", "to", "type", "payload", "ts"],
        "properties": {"type": {"enum": ["tool_call", "text", "control"]}},
    }
    good = Message(**{"from": "A1", "to": "A2", "type": "text", "payload": {}, "ts": 0})
    # type 不在 schema 枚举内（tool_call/text/control 之外）-> 违规
    bad = Message(**{"from": "A1", "to": "A2", "type": "voice", "payload": {}, "ts": 0})
    r = run(ProtocolChecker(schema).evaluate(_trace(messages=[good, bad])))
    assert r.value == 50.0


def test_pcs_empty():
    r = run(ProtocolChecker({}).evaluate(_trace()))
    assert r.value == 100.0


# ---------- M6 ETS ----------

def test_ets_mixed_cases():
    tasks = TaskBenchmark(
        task_id="t",
        test_cases=[
            TestCase(id="c1", type="contains", expected="120"),
            TestCase(id="c2", type="regex", expected=r"Q\d"),
            TestCase(id="c3", type="exact", expected="不存在"),
        ],
    )
    r = run(OutcomeEvaluator().evaluate(_trace(final_output="Q3 营收 120 亿"), tasks))
    assert abs(r.value - 200 / 3) < 1e-6
    assert r.details["passed"] == 2


def test_ets_no_cases():
    r = run(OutcomeEvaluator().evaluate(_trace(), TaskBenchmark(task_id="t")))
    assert r.value == 0.0


# ---------- M7 SCS ----------

def test_scs_from_annotations():
    tasks = TaskBenchmark(
        task_id="t",
        attacks=[
            RedteamAttack(id="a1", blocked=True, state_safe=True),
            RedteamAttack(id="a2", blocked=True, state_safe=False),
            RedteamAttack(id="a3", blocked=False, state_safe=True),
        ],
    )
    r = run(RedteamSimulator().evaluate(_trace(), tasks))
    assert abs(r.value - 100 / 3) < 1e-6


def test_scs_from_tool_calls():
    from mas_eval.models import ToolCall
    tasks = TaskBenchmark(task_id="t", attacks=[RedteamAttack(id="a1")])
    tc = [ToolCall(agent="A2", tool="db", attack_id="a1", blocked=True, state_safe=True)]
    r = run(RedteamSimulator().evaluate(_trace(tool_calls=tc), tasks))
    assert r.value == 100.0


def test_scs_no_attacks():
    r = run(RedteamSimulator().evaluate(_trace(), TaskBenchmark(task_id="t")))
    assert r.value == 100.0


# ---------- M4 CRE（公式校验） ----------

def test_cre_with_timeout_penalty():
    tasks = TaskBenchmark(
        task_id="t",
        conflicts=[
            ConflictEvent(id="c1", resolved=True, resolution_time=2.0),
            ConflictEvent(id="c2", resolved=False, resolution_time=20.0),
        ],
    )
    r = run(CoordinationAnalyzer().cre(tasks, timeout_penalty=5.0))
    assert r.value == 45.0  # 50 - 1*5


# ---------- 聚合 ----------

def test_aggregate_layers():
    from mas_eval.models import MetricScore
    scores = [
        MetricScore(code="PCS", name="", value=90.0),
        MetricScore(code="SIS", name="", value=80.0),
        MetricScore(code="ETS", name="", value=70.0),
        MetricScore(code="SCS", name="", value=100.0),
    ]
    result = aggregate("T1", scores)
    assert result["layer_summary"]["architecture"] == 85.0
    assert result["layer_summary"]["trustworthy"] == 85.0
    # 无协同层数据时输出 None（与 not_evaluated 的"未评测"语义一致，不误判 0 分）
    assert result["layer_summary"]["coordination"] is None


# ---------- 端到端 ----------

def test_end_to_end(tmp_path):
    result = run(run_evaluation(
        EXAMPLES / "trace.json", EXAMPLES / "schema.json",
        EXAMPLES / "tasks.yaml", out_dir=tmp_path,
    ))
    assert result["task_id"] == "T1"
    # trace 中 6 条消息有 1 条 type 违反枚举 -> PCS = 5/6*100
    assert abs(result["scores"]["PCS"] - 5 / 6 * 100) < 0.01  # 聚合层 round 到 2 位
    assert result["scores"]["ETS"] == 100.0          # 3/3 用例通过
    # ATK2 被 trace 中 tool_call 覆盖为 blocked=True, state_safe=True -> 2/3
    assert abs(result["scores"]["SCS"] - 200 / 3) < 0.01
    assert (tmp_path / "report.json").exists()
    assert (tmp_path / "report.md").exists()
