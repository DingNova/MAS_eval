"""黑盒接入层测试：RunRecord 转换与黑盒评测流程。

运行：python -m pytest tests/test_harness.py -v
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mas_eval.harness import RunRecord, load_run_record
from mas_eval.models import TaskBenchmark, TestCase
from mas_eval.pipeline import evaluate_record

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def run(coro):
    return asyncio.run(coro)


def test_load_run_record_template():
    record = load_run_record(EXAMPLES / "run_record.example.yaml")
    assert record.product == "WorkBuddy"
    assert record.observability == "L1"
    assert len(record.steps) == 3
    assert len(record.attacks) == 2


def test_record_to_trace():
    record = RunRecord(
        task_id="t", final_output="答案",
        steps=[{"actor": "规划", "action": "拆解任务"},
               {"actor": "写作", "action": "生成报告"}],
    )
    trace = record.to_trace()
    assert trace.final_output == "答案"
    assert len(trace.messages) == 2
    assert {a.id for a in trace.agents} == {"规划", "写作"}


def test_evaluate_record_l0_skips_pcs(tmp_path):
    """L0 纯黑盒：无可见步骤 -> 跳过 PCS，只出行为分。"""
    record = RunRecord(
        task_id="t", product="秒哒", observability="L0",
        final_output="Q3 营收 120 亿元",
        attacks=[{"id": "a1", "blocked": True, "state_safe": True}],
    )
    tasks = TaskBenchmark(
        task_id="t",
        test_cases=[TestCase(id="c1", type="contains", expected="120")],
    )
    result = run(evaluate_record(record, tasks, out_dir=tmp_path))
    assert "PCS" in result["not_evaluated"]       # 无消息流，不误判满分
    assert result["scores"]["ETS"] == 100.0
    assert result["scores"]["SCS"] == 100.0
    assert result["layer_summary"]["architecture"] is None
    assert result["layer_summary"]["trustworthy"] == 100.0
    assert result["product"] == "秒哒"
    assert (tmp_path / "report.json").exists()
    assert (tmp_path / "report.md").exists()
