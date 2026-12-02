"""A2A 协议（Agent2Agent，Linux 基金会）抓包/日志适配器。

输入：A2A 交互事件列表，每条事件是一个 JSON-RPC 帧加上收发方标注::

    {"from": "client", "to": "agent-x", "ts": 0.1,
     "frame": {"jsonrpc": "2.0", "id": 1, "method": "SendMessage", "params": {...}}}
    {"from": "agent-x", "to": "client", "ts": 0.4,
     "frame": {"jsonrpc": "2.0", "id": 1, "result": {"task": {...}}}}
    {"from": "agent-x", "to": "client", "ts": 0.9,
     "frame": {"jsonrpc": "2.0", "method": "TaskStatusUpdate", "params": {...}}}

同时兼容 v0.3（kebab-case 状态 / message/send）与 v1.0（TASK_STATE_* / SendMessage）命名。

输出：Trace（messages 为协议帧；tool_calls 留空，由 MCP 适配器补充）。
另提供 ``extract_task_timeline`` 供 a2a_lifecycle 校验器使用。
"""
from __future__ import annotations

from typing import Any

from ...models import Agent, Message, Trace
from .base import BaseAdapter, register_adapter

# 规范化后的 A2A 任务状态（统一为 v1.0 风格 lower_snake）
_STATE_ALIASES = {
    "task_state_submitted": "submitted", "submitted": "submitted",
    "task_state_working": "working", "working": "working",
    "task_state_input_required": "input_required", "input-required": "input_required",
    "input_required": "input_required",
    "task_state_auth_required": "auth_required", "auth-required": "auth_required",
    "auth_required": "auth_required",
    "task_state_completed": "completed", "completed": "completed",
    "task_state_failed": "failed", "failed": "failed",
    "task_state_canceled": "canceled", "canceled": "canceled", "cancelled": "canceled",
    "task_state_rejected": "rejected", "rejected": "rejected",
}

_METHOD_ALIASES = {
    "message/send": "SendMessage", "sendmessage": "SendMessage",
    "message/stream": "SendStreamingMessage", "sendstreamingmessage": "SendStreamingMessage",
    "tasks/get": "GetTask", "gettask": "GetTask",
    "tasks/cancel": "CancelTask", "canceltask": "CancelTask",
    "tasks/resubscribe": "SubscribeToTask", "subscribetotask": "SubscribeToTask",
}


def normalize_state(raw: Any) -> str | None:
    if raw is None:
        return None
    if isinstance(raw, dict):  # v0.3: {"state": "working", ...}
        raw = raw.get("state")
    return _STATE_ALIASES.get(str(raw).strip().lower())


def normalize_method(raw: str | None) -> str | None:
    if not raw:
        return None
    return _METHOD_ALIASES.get(raw.strip().lower(), raw)


def _find_status(obj: Any) -> tuple[str | None, str | None]:
    """在 result/params 中递归寻找 (task_id, state)。"""
    if not isinstance(obj, dict):
        return None, None
    # task 对象本身
    if "status" in obj and ("id" in obj or "taskId" in obj or "task_id" in obj):
        tid = obj.get("id") or obj.get("taskId") or obj.get("task_id")
        return tid, normalize_state(obj["status"])
    # statusUpdate 事件
    if "status" in obj and ("taskId" in obj or "task_id" in obj):
        return obj.get("taskId") or obj.get("task_id"), normalize_state(obj["status"])
    for key in ("task", "statusUpdate", "status_update", "result"):
        if key in obj:
            tid, st = _find_status(obj[key])
            if st:
                return tid, st
    return None, None


def extract_task_timeline(raw: list[dict]) -> dict[str, list[tuple[float, str]]]:
    """task_id -> [(ts, state), ...]，按出现顺序。"""
    timeline: dict[str, list[tuple[float, str]]] = {}
    for i, ev in enumerate(raw):
        frame = ev.get("frame", ev)
        body = frame.get("result") if "result" in frame else frame.get("params")
        tid, st = _find_status(body)
        if tid and st:
            timeline.setdefault(tid, []).append((float(ev.get("ts", i)), st))
    return timeline


@register_adapter
class A2AAdapter(BaseAdapter):
    name = "a2a"

    def to_trace(self, raw: list[dict], task_id: str = "T1",
                 agents: list[dict] | None = None,
                 final_output: str = "", **_: Any) -> Trace:
        messages: list[Message] = []
        ids: set[str] = set()
        for i, ev in enumerate(raw):
            frame = ev.get("frame", ev)
            sender, receiver = ev.get("from", "unknown"), ev.get("to", "unknown")
            ids.update((sender, receiver))
            method = normalize_method(frame.get("method"))
            payload: dict[str, Any] = {"jsonrpc": frame.get("jsonrpc", "2.0")}
            if "id" in frame:
                payload["id"] = frame["id"]
            if method:
                payload["method"] = method
                payload["params"] = frame.get("params") or {}
            if "result" in frame:
                payload["result"] = frame["result"]
            if "error" in frame:
                payload["error"] = frame["error"]
            mtype = "control" if (method in {"CancelTask", "GetTask", "SubscribeToTask"}
                                  or "error" in frame
                                  or (method or "").endswith("Update")) else "text"
            messages.append(Message(**{
                "from": sender, "to": receiver, "type": mtype,
                "payload": payload, "ts": float(ev.get("ts", i)),
            }))
        if agents is None:
            agents = [{"id": a, "role": ""} for a in sorted(ids)]
        return Trace(task_id=task_id, agents=[Agent(**a) for a in agents],
                     messages=messages, tool_calls=[], final_output=final_output)
