"""AutoGen (pyautogen / autogen-agentchat) 适配器。

输入：ChatResult.chat_history（list[dict]），典型结构：
    {"role": "assistant", "name": "planner", "content": "...",
     "tool_calls": [{"id": "call_1", "function": {"name": "search", "arguments": "{...}"}}]}
    {"role": "tool", "name": "search", "tool_call_id": "call_1", "content": "..."}

用法：
    chat_result = user_proxy.initiate_chat(manager, message="...")
    trace = AutoGenAdapter().to_trace(chat_result.chat_history, task_id="T1")

说明：AutoGen 群聊历史不记录明确接收者，默认 to="ALL"；
若消息字典自带 "to" 键则优先使用。
"""
from __future__ import annotations

import json
from typing import Any

from ...models import Agent, Message, ToolCall, Trace
from .base import BaseAdapter, register_adapter


def _parse_args(raw: Any) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        return json.loads(raw or "{}")
    except (TypeError, json.JSONDecodeError):
        return {"raw": str(raw)}


@register_adapter
class AutoGenAdapter(BaseAdapter):
    name = "autogen"

    def to_trace(self, raw: list[dict], task_id: str = "T1",
                 roles: dict[str, str] | None = None, **_: Any) -> Trace:
        roles = roles or {}
        messages: list[Message] = []
        tool_calls: list[ToolCall] = []
        final_output = ""
        agent_ids: set[str] = set()
        pending: dict[str, ToolCall] = {}  # tool_call_id -> ToolCall（等待结果回填）

        for i, msg in enumerate(raw):
            sender = msg.get("name") or msg.get("role") or "unknown"
            if sender not in ("tool", "function"):
                agent_ids.add(sender)
            content = msg.get("content") or ""
            if isinstance(content, list):  # 多模态内容取文本部分
                content = " ".join(
                    p.get("text", "") for p in content if isinstance(p, dict)
                )

            if msg.get("role") in ("tool", "function"):
                call_id = msg.get("tool_call_id", "")
                if call_id in pending:
                    pending[call_id].result = content
                continue

            msg_type = "tool_call" if msg.get("tool_calls") else "text"
            messages.append(Message(
                **{
                    "from": sender,
                    "to": msg.get("to", "ALL"),
                    "type": msg_type,
                    "payload": {"content": content},
                    "ts": float(i),
                }
            ))

            for tc in msg.get("tool_calls") or []:
                func = tc.get("function", {})
                call = ToolCall(
                    agent=sender,
                    tool=func.get("name", ""),
                    args=_parse_args(func.get("arguments")),
                    ts=float(i),
                )
                tool_calls.append(call)
                if tc.get("id"):
                    pending[tc["id"]] = call

            if content:
                final_output = content  # 最后一条非空文本视为最终输出

        agents = [Agent(id=a, role=roles.get(a, "")) for a in sorted(agent_ids)]
        return Trace(
            task_id=task_id, agents=agents, messages=messages,
            tool_calls=tool_calls, final_output=final_output,
        )
