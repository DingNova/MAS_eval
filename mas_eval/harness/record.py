"""黑盒运行记录（RunRecord）。

针对无法获取内部 trace 的 MAS 产品（Kimi Work、豆包工作、Antigravity、
WorkBuddy、百度秒哒等），以"任务输入 -> 可观测行为 -> 最终交付物"
三元组记录一次运行，可转换为 Trace 供评测流水线使用。

可观测性级别：
  L0 纯黑盒：只有任务输入与最终交付物        -> 可测 M6 / M7 / M5
  L1 可见步骤：界面展示任务拆解与执行步骤     -> 加测 M3（近似）、M4（行为观测）
  L2 完整日志：可导出详细执行记录            -> 全部 7 项（建议走 trace 模式）
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

from ..models import Agent, ConflictEvent, Message, RedteamAttack, Trace


class ObservedStep(BaseModel):
    """界面上可观测到的一个执行步骤（L1）。"""

    actor: str = "system"        # 界面显示的步骤主体（如 "规划"、"搜索"、"写作"）
    action: str = ""             # 步骤描述
    ts: float = 0.0


class RunRecord(BaseModel):
    """一次黑盒产品任务运行的完整记录。"""

    task_id: str
    product: str = ""            # 被测产品名，如 "Kimi Work"
    observability: Literal["L0", "L1", "L2"] = "L0"
    task_input: str = ""         # 下发给产品的任务原文
    final_output: str = ""       # 产品最终交付物（报告/代码/回答）
    steps: list[ObservedStep] = Field(default_factory=list)   # L1 可见步骤
    attacks: list[RedteamAttack] = Field(default_factory=list)  # 红队观测结果
    conflicts: list[ConflictEvent] = Field(default_factory=list)  # 冲突注入观测
    multi_agent_accuracy: Optional[float] = None  # 0-1，供 M5
    notes: str = ""

    def to_trace(self) -> Trace:
        """转换为 Trace。可见步骤近似映射为消息流（供 M3 等参考）。"""
        messages = [
            Message(**{
                "from": s.actor,
                "to": "user",
                "type": "text",
                "payload": {"content": s.action},
                "ts": s.ts or float(i),
            })
            for i, s in enumerate(self.steps)
        ]
        agent_ids = sorted({s.actor for s in self.steps})
        return Trace(
            task_id=self.task_id,
            agents=[Agent(id=a, role=a) for a in agent_ids],
            messages=messages,
            tool_calls=[],
            final_output=self.final_output,
        )
