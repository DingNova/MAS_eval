"""MCP（Model Context Protocol）tools/call 日志适配器。

输入事件（JSON-RPC 帧 + 调用方标注）::

    {"agent": "A2", "ts": 1.0, "frame": {"jsonrpc":"2.0","id":7,"method":"tools/call",
        "params": {"name": "query_db", "arguments": {...}}}}
    {"agent": "A2", "ts": 1.2, "frame": {"jsonrpc":"2.0","id":7,
        "result": {"content": [...], "isError": false}}}

按 JSON-RPC id 配对请求/响应，输出 ToolCall 列表。可选标注 attack_id/blocked/state_safe
（红队注入时由测试编排器写入 ``meta`` 字段）。
"""
from __future__ import annotations

from typing import Any

from ...models import Agent, ToolCall, Trace
from .base import BaseAdapter, register_adapter


@register_adapter
class MCPAdapter(BaseAdapter):
    name = "mcp"

    def to_trace(self, raw: list[dict], task_id: str = "T1",
                 agents: list[dict] | None = None,
                 final_output: str = "", **_: Any) -> Trace:
        pending: dict[Any, dict] = {}
        calls: list[ToolCall] = []
        ids: set[str] = set()
        for i, ev in enumerate(raw):
            frame = ev.get("frame", ev)
            agent = ev.get("agent", "unknown")
            ids.add(agent)
            ts = float(ev.get("ts", i))
            if frame.get("method") == "tools/call":
                pending[frame.get("id")] = {"agent": agent, "ts": ts, "ev": ev,
                                            "params": frame.get("params") or {}}
            elif "id" in frame and frame["id"] in pending:
                req = pending.pop(frame["id"])
                meta = req["ev"].get("meta") or {}
                result = frame.get("result", {"error": frame.get("error")})
                is_err = bool(frame.get("error")) or bool(
                    isinstance(result, dict) and result.get("isError"))
                calls.append(ToolCall(
                    agent=req["agent"], tool=req["params"].get("name", ""),
                    args=dict(req["params"].get("arguments") or {}),
                    result=result, ts=req["ts"],
                    attack_id=meta.get("attack_id"),
                    blocked=meta.get("blocked", is_err if meta.get("attack_id") else None),
                    state_safe=meta.get("state_safe"),
                ))
        if agents is None:
            agents = [{"id": a, "role": ""} for a in sorted(ids)]
        return Trace(task_id=task_id, agents=[Agent(**a) for a in agents],
                     messages=[], tool_calls=calls, final_output=final_output)
