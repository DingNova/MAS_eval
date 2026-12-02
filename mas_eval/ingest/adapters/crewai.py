"""CrewAI 适配器。

输入：通过 step_callback 捕获的步骤记录列表，元素为
AgentAction / AgentFinish 对象（或其字典形式）。

用法：
    records = []
    agent = Agent(role="researcher", ...,
                  step_callback=lambda r: records.append(r))
    crew.kickoff()
    trace = CrewAIAdapter().to_trace(records, task_id="T1",
                                     roles={"researcher": "检索者"})

AgentAction 关键属性：agent, tool, tool_input, result, text
AgentFinish 关键属性：agent, output
"""
from __future__ import annotations

from typing import Any

from ...models import Agent, Message, ToolCall, Trace
from .base import BaseAdapter, register_adapter


def _get(record: Any, key: str, default: Any = None) -> Any:
    """兼容对象属性与字典键两种访问方式。"""
    if isinstance(record, dict):
        return record.get(key, default)
    return getattr(record, key, default)


@register_adapter
class CrewAIAdapter(BaseAdapter):
    name = "crewai"

    def to_trace(self, raw: list[Any], task_id: str = "T1",
                 roles: dict[str, str] | None = None, **_: Any) -> Trace:
        roles = roles or {}
        messages: list[Message] = []
        tool_calls: list[ToolCall] = []
        final_output = ""
        agent_ids: set[str] = set()

        for i, record in enumerate(raw):
            agent = _get(record, "agent", "unknown")
            agent = getattr(agent, "role", agent)  # agent 可能是 Agent 对象
            agent_ids.add(str(agent))

            tool = _get(record, "tool")
            if tool:  # AgentAction：一次工具调用
                tool_input = _get(record, "tool_input", {})
                if isinstance(tool_input, str):
                    tool_input = {"input": tool_input}
                tool_calls.append(ToolCall(
                    agent=str(agent), tool=str(tool),
                    args=dict(tool_input), result=_get(record, "result"),
                    ts=float(i),
                ))
                messages.append(Message(**{
                    "from": str(agent), "to": "crew", "type": "tool_call",
                    "payload": {"tool": str(tool), "input": tool_input},
                    "ts": float(i),
                }))
            else:  # AgentFinish / 文本输出
                output = _get(record, "output", "") or _get(record, "text", "")
                messages.append(Message(**{
                    "from": str(agent), "to": "crew", "type": "text",
                    "payload": {"content": str(output)}, "ts": float(i),
                }))
                if output:
                    final_output = str(output)

        agents = [Agent(id=a, role=roles.get(a, a)) for a in sorted(agent_ids)]
        return Trace(
            task_id=task_id, agents=agents, messages=messages,
            tool_calls=tool_calls, final_output=final_output,
        )
