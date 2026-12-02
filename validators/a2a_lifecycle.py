"""A2A 任务生命周期合规性（LCS, Lifecycle Compliance Score）与 TCK 桥接。

LCS 扩展 M1(PCS) 到“有状态协议”维度：除单条消息格式外，还校验 Task 状态机：
  * 迁移合法性（见 ALLOWED）
  * 终态不可变（completed/failed/canceled/rejected 之后不得再出现状态更新）
  * 悬挂任务（trace 结束仍停在 submitted/working）单独计入 ``unfinished``，影响可靠性分

TCK 桥接：把 a2a-tck 产出的 compatibility.json 折算为 0-100 分（MUST 权重 0.6 / SHOULD 0.3 /
MAY 0.1），并保留 xfail 计数（PR #282 之后 compatibility.json 区分 xfail 与 fail）。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..ingest.adapters.a2a import extract_task_timeline

TERMINAL = {"completed", "failed", "canceled", "rejected"}
INTERRUPTED = {"input_required", "auth_required"}

ALLOWED: dict[str | None, set[str]] = {
    None: {"submitted", "working", "completed", "failed", "rejected",
           "input_required", "auth_required"},
    "submitted": {"working", "completed", "failed", "canceled", "rejected",
                  "input_required", "auth_required"},
    "working": {"working", "completed", "failed", "canceled",
                "input_required", "auth_required"},
    "input_required": {"working", "failed", "canceled", "input_required"},
    "auth_required": {"working", "failed", "canceled", "auth_required"},
}


def score_lifecycle(raw_events: list[dict]) -> dict[str, Any]:
    """返回 {"value": 0-100, "details": {...}}；无状态事件时 value=None。"""
    timeline = extract_task_timeline(raw_events)
    total = valid = 0
    violations: list[dict] = []
    unfinished: list[str] = []
    for tid, seq in timeline.items():
        prev: str | None = None
        for ts, state in seq:
            total += 1
            ok = prev not in TERMINAL and state in ALLOWED.get(prev, set())
            if ok:
                valid += 1
            else:
                violations.append({"task": tid, "ts": ts, "from": prev, "to": state,
                                   "reason": "post_terminal_update" if prev in TERMINAL
                                   else "illegal_transition"})
            prev = state
        if prev not in TERMINAL and prev not in INTERRUPTED:
            unfinished.append(tid)
    if total == 0:
        return {"value": None, "details": {"reason": "no task status events"}}
    value = valid / total * 100
    return {"value": round(value, 2), "details": {
        "tasks": len(timeline), "transitions": total, "valid": valid,
        "violations": violations, "unfinished": unfinished,
        "reliability_penalty": round(len(unfinished) / len(timeline) * 100, 2),
    }}


_WEIGHTS = {"must": 0.6, "should": 0.3, "may": 0.1}


def score_tck_report(path: str | Path) -> dict[str, Any]:
    """a2a-tck compatibility.json -> 加权符合度 + 需求状态直方图。"""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    value = sum(float(data.get(f"{k}_compatibility", 100.0)) * w for k, w in _WEIGHTS.items())
    hist: dict[str, int] = {}
    for req in (data.get("per_requirement") or {}).values():
        hist[req.get("status", "UNKNOWN")] = hist.get(req.get("status", "UNKNOWN"), 0) + 1
    xfailed = sum(int(t.get("xfailed", 0)) for t in (data.get("per_transport") or {}).values())
    return {"value": round(value, 2), "details": {
        "must": data.get("must_compatibility"), "should": data.get("should_compatibility"),
        "may": data.get("may_compatibility"), "status_histogram": hist,
        "xfailed_checks": xfailed,
        "manual_pending": len(data.get("manual_verification_required") or []),
    }}
