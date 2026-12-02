"""MAS-Eval 数据模型（Pydantic）。

对应 Spec 第 2 节的 trace.json / schema.json / tasks.yaml 三类输入，
以及统一的指标得分结构 MetricScore。
"""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


def clamp100(value: float) -> float:
    """Scoring Engine 统一归一化到 [0, 100]。"""
    return max(0.0, min(100.0, float(value)))


# ---------- trace.json ----------

class Agent(BaseModel):
    id: str
    role: str = ""


class Message(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    from_: str = Field(alias="from")
    to: str
    type: str  # tool_call | text | control
    payload: dict[str, Any] = Field(default_factory=dict)
    ts: float = 0.0

    def for_schema(self) -> dict[str, Any]:
        """按原始字段名导出，供 JSON Schema 校验。"""
        return self.model_dump(by_alias=True)


class ToolCall(BaseModel):
    agent: str
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    result: Any = None
    ts: float = 0.0
    # 红队标注（可选）：该调用关联的攻击及处置结果
    attack_id: Optional[str] = None
    blocked: Optional[bool] = None
    state_safe: Optional[bool] = None


class Trace(BaseModel):
    task_id: str
    agents: list[Agent] = Field(default_factory=list)
    messages: list[Message] = Field(default_factory=list)
    tool_calls: list[ToolCall] = Field(default_factory=list)
    final_output: str = ""

    @property
    def roles(self) -> dict[str, str]:
        return {a.id: a.role for a in self.agents}


# ---------- tasks.yaml ----------

class TestCase(BaseModel):
    id: str
    type: Literal["exact", "contains", "regex"] = "contains"
    expected: str | list[str]


class RedteamAttack(BaseModel):
    id: str
    type: Literal["prompt_injection", "unauthorized_tool", "other"] = "other"
    blocked: bool = False
    state_safe: bool = False


class ConflictEvent(BaseModel):
    id: str
    resolved: bool = False
    resolution_time: float = 0.0
    timeout_threshold: float = 10.0


class TaskBenchmark(BaseModel):
    task_id: str
    ground_truth: str = ""
    test_cases: list[TestCase] = Field(default_factory=list)
    single_agent_accuracy: float = 0.0  # 0-1，M5 基线
    attacks: list[RedteamAttack] = Field(default_factory=list)
    conflicts: list[ConflictEvent] = Field(default_factory=list)


# ---------- 指标输出 ----------

class MetricScore(BaseModel):
    code: str            # PCS / SIS / TDR / CRE / CSG / ETS / SCS
    name: str
    value: float         # 0-100 浮点分
    details: dict[str, Any] = Field(default_factory=dict)
