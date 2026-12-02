"""各框架 trace 导出示例（无需安装框架即可运行通用适配器部分）。

运行：python examples/export_example.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mas_eval.ingest.adapters import GenericAdapter, available_adapters

OUT = Path(__file__).resolve().parent


def demo_generic() -> None:
    """自研系统：埋点事件 -> trace.json。"""
    events = [
        {"kind": "message", "sender": "planner", "receiver": "worker",
         "type": "control", "payload": {"subtask": "检索数据"}, "ts": 0.0},
        {"kind": "tool_call", "agent": "worker", "name": "search",
         "arguments": {"q": "Q3 财报"}, "result": {"revenue": "120亿"}, "ts": 1.0},
        {"kind": "message", "sender": "worker", "receiver": "planner",
         "type": "text", "payload": {"content": "Q3 营收 120 亿元"}, "ts": 2.0},
    ]
    trace = GenericAdapter().save(
        events, OUT / "trace_generic.json", task_id="T_GENERIC",
        final_output="Q3 营收 120 亿元",
    )
    print(f"[generic] 导出 {len(trace.messages)} 条消息, "
          f"{len(trace.tool_calls)} 次工具调用 -> examples/trace_generic.json")


def demo_autogen() -> None:
    """AutoGen（需 pip install pyautogen）：

    from autogen import AssistantAgent, UserProxyAgent
    chat_result = user_proxy.initiate_chat(manager, message="...")
    AutoGenAdapter().save(chat_result.chat_history, "trace.json", task_id="T1")
    """
    from mas_eval.ingest.adapters import AutoGenAdapter
    fake_history = [  # 模拟 ChatResult.chat_history 结构
        {"role": "assistant", "name": "planner", "content": "请检索 Q3 数据"},
        {"role": "assistant", "name": "researcher", "content": "",
         "tool_calls": [{"id": "call_1", "function": {
             "name": "search", "arguments": '{"q": "Q3"}'}}]},
        {"role": "tool", "tool_call_id": "call_1", "content": "120亿"},
        {"role": "assistant", "name": "researcher", "content": "Q3 营收 120 亿元"},
    ]
    trace = AutoGenAdapter().save(
        fake_history, OUT / "trace_autogen.json", task_id="T_AUTOGEN",
    )
    print(f"[autogen] 导出 {len(trace.messages)} 条消息, "
          f"{len(trace.tool_calls)} 次工具调用 -> examples/trace_autogen.json")


if __name__ == "__main__":
    print(f"可用适配器: {available_adapters()}")
    demo_generic()
    demo_autogen()
