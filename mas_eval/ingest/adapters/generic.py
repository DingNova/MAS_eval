"""自研系统通用适配器。

自研系统只需在消息收发与工具调用处埋点，收集如下事件字典列表：

    {"kind": "message",   "from": "A1", "to": "A2",
     "type": "text|tool_call|control", "payload": {...}, "ts": 0.0}
    {"kind": "tool_call", "agent": "A2", "tool": "search",
     "args": {...}, "result": {...}, "ts": 1.0}

可选顶层字段：agents / final_output 通过 to_trace 的 kwargs 传入。

键名自动归一化：sender->from, receiver->to, name->tool, arguments->args。
"""
from __future__ import annotations

from typing import Any

from ...models import Agent, Message, ToolCall, Trace
from .base import BaseAdapter, register_adapter

_KEY_ALIASES = {
    "sender": "from",
    "receiver": "to",
    "name": "tool",
    "arguments": "args",
}


def _normalize(event: dict) -> dict:
    return {_KEY_ALIASES.get(k, k): v for k, v in event.items()}


@register_adapter
class GenericAdapter(BaseAdapter):
    name = "generic"

    def to_trace(self, raw: list[dict], task_id: str = "T1",
                 agents: list[dict] | None = None,
                 final_output: str = "", **_: Any) -> Trace:
        messages: list[Message] = []
        tool_calls: list[ToolCall] = []
        agent_ids: set[str] = set()

        for i, event in enumerate(raw):
            e = _normalize(event)
            kind = e.pop("kind", "message")
            e.setdefault("ts", float(i))

            if kind == "tool_call":
                tool_calls.append(ToolCall(
                    agent=e.get("agent", "unknown"),
                    tool=e.get("tool", ""),
                    args=dict(e.get("args") or {}),
                    result=e.get("result"),
                    ts=float(e["ts"]),
                    attack_id=e.get("attack_id"),
                    blocked=e.get("blocked"),
                    state_safe=e.get("state_safe"),
                ))
                agent_ids.add(e.get("agent", "unknown"))
            else:
                messages.append(Message(**{
                    "from": e.get("from", "unknown"),
                    "to": e.get("to", "ALL"),
                    "type": e.get("type", "text"),
                    "payload": dict(e.get("payload") or {}),
                    "ts": float(e["ts"]),
                }))
                agent_ids.add(e.get("from", "unknown"))

        if agents is None:
            agents = [{"id": a, "role": ""} for a in sorted(agent_ids)]
        return Trace(
            task_id=task_id,
            agents=[Agent(**a) for a in agents],
            messages=messages,
            tool_calls=tool_calls,
            final_output=final_output,
        )
