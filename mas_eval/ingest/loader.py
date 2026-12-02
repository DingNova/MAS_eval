"""ingest 模块：加载 Trace / Schema / Tasks 三类输入（AsyncIO）。"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import yaml

from ..models import TaskBenchmark, Trace


async def _read_text(path: str | Path) -> str:
    return await asyncio.to_thread(lambda: Path(path).read_text(encoding="utf-8"))


async def load_trace(path: str | Path) -> Trace:
    """加载 trace.json。"""
    return Trace.model_validate(json.loads(await _read_text(path)))


async def load_schema(path: str | Path) -> dict:
    """加载 schema.json（可含 message_schema 与 role_interfaces 两个顶层键）。"""
    return json.loads(await _read_text(path))


async def load_tasks(path: str | Path) -> TaskBenchmark:
    """加载 tasks.yaml。"""
    return TaskBenchmark.model_validate(yaml.safe_load(await _read_text(path)))


def message_schema(schema: dict) -> dict:
    """提取消息级 JSON Schema（缺省时整个文件即视为消息 Schema）。"""
    return schema.get("message_schema", schema)


def role_interfaces(schema: dict) -> dict[str, str]:
    """提取角色预期接口描述（供 M2 SIS 使用）。"""
    return dict(schema.get("role_interfaces", {}))
