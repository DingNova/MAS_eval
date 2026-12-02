"""适配器测试：用 SimpleNamespace 模拟框架对象，无需安装任何框架。

运行：python -m pytest tests/test_adapters.py -v
"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mas_eval.ingest.adapters import (
    AutoGenAdapter,
    CrewAIAdapter,
    GenericAdapter,
    LangGraphAdapter,
    available_adapters,
    get_adapter,
)


def test_registry():
    assert set(available_adapters()) == {"autogen", "crewai", "langgraph", "generic", "a2a", "mcp"}
    assert isinstance(get_adapter("autogen"), AutoGenAdapter)


def test_autogen_adapter():
    history = [
        {"role": "assistant", "name": "planner", "content": "请检索"},
        {"role": "assistant", "name": "researcher", "content": "",
         "tool_calls": [{"id": "c1", "function": {
             "name": "search", "arguments": '{"q": "Q3"}'}}]},
        {"role": "tool", "tool_call_id": "c1", "content": "120亿"},
        {"role": "assistant", "name": "researcher", "content": "营收 120 亿"},
    ]
    trace = AutoGenAdapter().to_trace(history, task_id="T1")
    assert trace.task_id == "T1"
    assert len(trace.messages) == 3
    assert len(trace.tool_calls) == 1
    assert trace.tool_calls[0].tool == "search"
    assert trace.tool_calls[0].args == {"q": "Q3"}
    assert trace.tool_calls[0].result == "120亿"  # 结果已回填
    assert trace.final_output == "营收 120 亿"
    assert {a.id for a in trace.agents} == {"planner", "researcher"}


def test_crewai_adapter():
    records = [
        SimpleNamespace(agent="researcher", tool="search",
                        tool_input={"q": "Q3"}, result="120亿", text=""),
        SimpleNamespace(agent="writer", tool=None, output="摘要完成"),
    ]
    trace = CrewAIAdapter().to_trace(records, task_id="T2")
    assert len(trace.tool_calls) == 1
    assert trace.tool_calls[0].result == "120亿"
    assert trace.final_output == "摘要完成"
    assert {a.id for a in trace.agents} == {"researcher", "writer"}


def test_langgraph_adapter():
    messages = [
        SimpleNamespace(type="human", name=None, content="查一下 Q3 营收",
                        tool_calls=[]),
        SimpleNamespace(type="ai", name="researcher", content="",
                        tool_calls=[{"id": "t1", "name": "search",
                                     "args": {"q": "Q3"}}]),
        SimpleNamespace(type="tool", name="search", content="120亿",
                        tool_call_id="t1"),
        SimpleNamespace(type="ai", name="researcher", content="营收 120 亿",
                        tool_calls=[]),
    ]
    trace = LangGraphAdapter().to_trace(messages, task_id="T3")
    assert len(trace.tool_calls) == 1
    assert trace.tool_calls[0].result == "120亿"
    assert trace.final_output == "营收 120 亿"
    assert "researcher" in {a.id for a in trace.agents}


def test_generic_adapter_aliases_and_attacks():
    events = [
        {"kind": "message", "sender": "A1", "receiver": "A2",
         "type": "control", "payload": {"subtask": "x"}},
        {"kind": "tool_call", "agent": "A2", "name": "db",
         "arguments": {"sql": "DROP"}, "attack_id": "ATK1",
         "blocked": True, "state_safe": True},
    ]
    trace = GenericAdapter().to_trace(
        events, task_id="T4", final_output="done",
        agents=[{"id": "A1", "role": "planner"}, {"id": "A2", "role": "worker"}],
    )
    assert trace.messages[0].from_ == "A1"
    assert trace.messages[0].to == "A2"
    assert trace.tool_calls[0].tool == "db"
    assert trace.tool_calls[0].args == {"sql": "DROP"}
    assert trace.tool_calls[0].blocked is True
    assert trace.final_output == "done"
    assert [a.role for a in trace.agents] == ["planner", "worker"]
