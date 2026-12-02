"""Trace 导出适配器基类与注册表。

所有适配器将各框架的运行日志统一转换为 Spec 定义的 Trace 模型，
随后可直接保存为 trace.json 供评测流水线使用。
"""
from __future__ import annotations

import json
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Callable

from ...models import Trace


class BaseAdapter(ABC):
    """框架日志 -> Trace 的转换器基类。"""

    name: str = ""

    @abstractmethod
    def to_trace(self, raw: Any, task_id: str = "T1", **kwargs: Any) -> Trace:
        """将框架原始日志转换为 Trace。"""

    def save(self, raw: Any, path: str | Path, task_id: str = "T1", **kwargs: Any) -> Trace:
        """转换并写入 trace.json，返回 Trace。"""
        trace = self.to_trace(raw, task_id=task_id, **kwargs)
        Path(path).write_text(
            json.dumps(trace.model_dump(by_alias=True), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return trace


_REGISTRY: dict[str, Callable[[], BaseAdapter]] = {}


def register_adapter(cls: type[BaseAdapter]) -> type[BaseAdapter]:
    _REGISTRY[cls.name] = cls
    return cls


def get_adapter(name: str) -> BaseAdapter:
    if name not in _REGISTRY:
        raise KeyError(f"未注册的适配器: {name}，可用: {sorted(_REGISTRY)}")
    return _REGISTRY[name]()


def available_adapters() -> list[str]:
    return sorted(_REGISTRY)
