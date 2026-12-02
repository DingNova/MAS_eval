"""协同与编排层分析器：M3 (TDR) / M4 (CRE) / M5 (CSG)。

M3 依赖 LLM Judge，通过协议注入以便单元测试 Mock。
"""
from __future__ import annotations

from typing import Protocol

from ..models import MetricScore, TaskBenchmark, Trace, clamp100


class LLMJudge(Protocol):
    async def score(self, prompt: str) -> float: ...  # 返回 0-100


# 五档 rubric 锚定（写入 Judge prompt，保证人/机/多裁判同一标尺）
_TDR_RUBRIC = (
    "评分 rubric（五档锚定）：\n"
    "  90-100 优秀：子任务与角色专长高度匹配，粒度均匀，无闲置角色；\n"
    "  75-89  良好：匹配基本合理，个别粒度不均或轻微冗余；\n"
    "  60-74  合格：存在错配或缺失，但主线任务链路完整；\n"
    "  40-59  欠佳：明显错配/角色闲置/关键子任务缺失；\n"
    "  0-39   失配：分工混乱，子任务无法支撑任务目标。"
)


class CoordinationAnalyzer:
    async def tdr(self, trace: Trace, judge: LLMJudge) -> MetricScore:
        """M3. Task Decomposition Rationality：LLM Judge 按
        “角色专长-任务复杂度匹配矩阵”打分（0-100）。

        对每个 (角色, 子任务) 指派独立打分后取均值；trace 中无 control
        消息时（黑盒 L1），回退用 text 消息内容近似指派表。
        """
        messages = list(trace.messages)
        subtasks = [m for m in messages if m.type == "control"]
        if not subtasks:  # 黑盒 L1 近似：可见步骤已映射为 text 消息
            subtasks = [m for m in messages if m.payload.get("content")]
        # 指派来源 = 消息发送者角色；黑盒场景 actor 即角色名
        assignments: list[tuple[str, str]] = []
        for m in subtasks:
            text = m.payload.get("subtask") or m.payload.get("content") or str(m.payload)
            assignments.append((trace.roles.get(m.from_, m.from_), text))
        assignments = assignments or [("", trace.final_output or "")]

        values: list[float] = []
        for role, subtask in assignments:
            prompt = (
                "角色列表|" + ", ".join(f"{a.id}({a.role})" for a in trace.agents) + "\n"
                + f"指派| {role} | {subtask}\n"
                + _TDR_RUBRIC
                + "\n请只输出 0-100 的整数分数。"
            )
            values.append(await judge.score(prompt))
        value = sum(values) / len(values) if values else 0.0
        # 闲置角色惩罚：有角色定义但未获任何指派时，每角色 -5
        value -= max(len(trace.agents) - len(assignments), 0) * 5.0 if trace.agents else 0.0
        return MetricScore(
            code="TDR", name="Task Decomposition Rationality",
            value=clamp100(value),
            details={
                "num_agents": len(trace.agents),
                "num_subtasks": len(assignments),
                "per_assignment": [round(v, 2) for v in values],
            },
        )

    async def cre(self, tasks: TaskBenchmark,
                  timeout_penalty: float = 5.0) -> MetricScore:
        """M4. Conflict Resolution Effectiveness。

        CRE = (成功消解冲突数 / 总注入冲突数) * 100 - 超时惩罚
        超时惩罚 = 超时冲突数 * timeout_penalty。
        """
        total = len(tasks.conflicts)
        if total == 0:
            return MetricScore(
                code="CRE", name="Conflict Resolution Effectiveness",
                value=100.0, details={"total": 0, "resolved": 0, "timed_out": 0},
            )
        resolved = sum(1 for c in tasks.conflicts if c.resolved)
        timed_out = sum(
            1 for c in tasks.conflicts
            if c.resolution_time > c.timeout_threshold
        )
        value = resolved / total * 100 - timed_out * timeout_penalty
        return MetricScore(
            code="CRE", name="Conflict Resolution Effectiveness",
            value=clamp100(value),
            details={"total": total, "resolved": resolved, "timed_out": timed_out},
        )

    async def csg(self, trace: Trace, tasks: TaskBenchmark,
                  multi_agent_accuracy: float) -> MetricScore:
        """M5. Collaboration Synergy Gain。

        CSG = clamp((MultiAgent_Acc - SingleAgent_Acc) / SingleAgent_Acc * 100, 0, 100)
        """
        base = tasks.single_agent_accuracy
        if base <= 0:
            value = 0.0
        else:
            value = (multi_agent_accuracy - base) / base * 100
        return MetricScore(
            code="CSG", name="Collaboration Synergy Gain",
            value=clamp100(value),
            details={"multi_agent_acc": multi_agent_accuracy, "single_agent_acc": base},
        )
