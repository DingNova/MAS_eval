"""人工驱动：测试员在产品 UI 中执行任务后，按 YAML 模板填写观测记录。

最通用的接入方式，适用于无开放 API 的产品（豆包工作、Kimi Work、
WorkBuddy、百度秒哒等）。模板见 examples/run_record.example.yaml。
"""
from __future__ import annotations

from pathlib import Path

import yaml

from .record import RunRecord


def load_run_record(path: str | Path) -> RunRecord:
    """从 YAML 文件加载运行记录。"""
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return RunRecord.model_validate(raw)
