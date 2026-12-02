"""LangGraph 适配器。

输入：图执行终态 state["messages"]（LangChain 消息列表），
元素为 BaseMessage 子类（AIMessage / ToolMessage / HumanMessage ...）
或其字典形式。

用法：
    final_state = graph.invoke({"messages": [("user", "...")]})
    trace = LangGraphAdapter().to_trace(final_state["messages"], task_id="T1")

说明：LangChain 消息用 name 字段标识发送 Agent（多智能体图通常设置），
缺失时按消息类型回退为 "ai" / "tool" / "human"。
"""
from __future__ import annotations

from typing import Any

from ...models import Agent, Message, ToolCall, Trace
from .base import BaseAdapter, register_adapter


def _get(msg: Any, key: str, default: Any = None) -> Any:
    if isinstance(msg, dict):
        return msg.get(key, default)
    return getattr(msg, key, default)


def _msg_type(msg: Any) -> str:
    t = _get(msg, "type", "") or type(msg).__name__.lower()
    return str(t).lower()


@register_adapter
class LangGraphAdapter(BaseAdapter):
    name = "langgraph"

    def to_trace(self, raw: list[Any], task_id: str = "T1",
                 roles: dict[str, str] | None = None, **_: Any) -> Trace:
        roles = roles or {}
        messages: list[Message] = []
        tool_calls: list[ToolCall] = []
        final_output = ""
        agent_ids: set[str] = set()
        pending: dict[str, ToolCall] = {}

        for i, msg in enumerate(raw):
            mtype = _msg_type(msg)
            sender = _get(msg, "name") or (
                "tool" if "tool" in mtype else ("human" if "human" in mtype else "ai")
            )
            content = _get(msg, "content", "")
            if isinstance(content, list):
                content = " ".join(
                    p.get("text", "") for p in content if isinstance(p, dict)
                )
            content = str(content)

            if "tool" in mtype:  # ToolMessage：回填工具结果
                call_id = _get(msg, "tool_call_id", "")
                if call_id in pending:
                    pending[call_id].result = content
                continue

            agent_ids.add(sender)
            tcs = _get(msg, "tool_calls") or []
            messages.append(Message(**{
                "from": sender,
                "to": _get(msg, "to", "ALL"),
                "type": "tool_call" if tcs else "text",
                "payload": {"content": content},
                "ts": float(i),
            }))

            for tc in tcs:
                tc = tc if isinstance(tc, dict) else {
                    "id": getattr(tc, "id", None),
                    "name": getattr(tc, "name", ""),
                    "args": getattr(tc, "args", {}),
                }
                call = ToolCall(
                    agent=sender, tool=tc.get("name", ""),
                    args=dict(tc.get("args") or {}), ts=float(i),
                )
                tool_calls.append(call)
                if tc.get("id"):
                    pending[tc["id"]] = call

            if content and "human" not in mtype:
                final_output = content

        agents = [Agent(id=a, role=roles.get(a, "")) for a in sorted(agent_ids)]
        return Trace(
            task_id=task_id, agents=agents, messages=messages,
            tool_calls=tool_calls, final_output=final_output,
        )
