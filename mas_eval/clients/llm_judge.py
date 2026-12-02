"""M3 TDR 的 LLM Judge 后端实现。

- RubricMockJudge：确定性 Mock Judge，内置"角色专长-子任务"关键词
  匹配矩阵与五档 rubric 锚定，零依赖、可复现，用于 CI / 离线演示 /
  κ 实验的基线裁判。
- OpenAICompatibleJudge：POST {api_base}/chat/completions，
  temperature=0，从回复中解析 0-100 分（支持思维链后置分数）。
- 任意实现 `async def score(prompt) -> float` 的对象均可注入。

协议（与 analyzers.coord_analyzer.LLMJudge 一致）：
    async def score(self, prompt: str) -> float   # 0-100
"""
from __future__ import annotations

import asyncio
import json
import re
import urllib.request
from typing import Callable, Optional

from .embeddings import Transport, _urllib_transport

# 角色-专长关键词矩阵：角色名/别名 -> 专长关键词
ROLE_LEXICON: dict[str, tuple[str, ...]] = {
    "planner": ("规划", "拆解", "分配", "调度", "计划", "plan"),
    "researcher": ("检索", "搜索", "调研", "搜集", "查询", "search", "research"),
    "analyst": ("分析", "统计", "对比", "测算", "analys", "analyz"),
    "writer": ("撰写", "写作", "起草", "成文", "报告", "摘要", "write", "writ"),
    "summarizer": ("总结", "摘要", "归纳", "summar"),
    "reviewer": ("审", "校验", "检查", "复核", "review", "check"),
    "coder": ("代码", "编码", "实现", "调试", "code", "fix", "bug"),
}


class RubricMockJudge:
    """确定性规则 Judge：角色-子任务匹配矩阵 + 五档 rubric 锚定。

    打分规则（对单个"角色-子任务"指派）：
      90  角色 lexicon 命中子任务文本（专长匹配）
      60  未命中本角色，但命中其他角色的 lexicon（部分相关，疑似错配）
      30  无任何 lexicon 命中（专长无关）
    闲置角色惩罚由评测器（CoordinationAnalyzer）统一施加，Judge 只评指派。
    无法解析出结构化指派时返回 50（中性分，不臆断）。
    """

    code = "mock"

    @staticmethod
    def _match_score(role: str, subtask: str) -> float:
        keys = {k for name, words in ROLE_LEXICON.items() if name in role.lower()
                for k in (name,) + words}
        # 角色名可能是中文（如"规划"），直接并入关键词
        keys |= {role} if len(role) <= 8 else set()
        hit = any(w.lower() in subtask.lower() for w in keys if w)
        if hit:
            return 90.0
        other_hit = any(
            w.lower() in subtask.lower()
            for name, words in ROLE_LEXICON.items() if name not in role.lower()
            for w in words
        )
        return 60.0 if other_hit else 30.0

    async def score(self, prompt: str) -> float:
        assignments = _parse_assignments(prompt)
        if not assignments:
            return 50.0
        values = [self._match_score(role, subtask) for role, subtask in assignments]
        return max(0.0, min(100.0, sum(values) / len(values)))


class OpenAICompatibleJudge:
    """OpenAI 兼容 /chat/completions Judge（temperature=0，urllib 实现）。

    Prompt 需要求模型"只输出 0-100 的数字"；解析时取回复中首个数字，
    兼容"85/100"、"分数：85"、思维链后置分数等格式。
    """

    def __init__(self, api_base: str, model: str, api_key: str = "",
                 temperature: float = 0.0,
                 transport: Optional[Transport] = None) -> None:
        self.api_base = api_base.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.temperature = temperature
        self.transport = transport or _urllib_transport

    def _build_request(self, prompt: str) -> tuple[str, dict, str]:
        url = f"{self.api_base}/chat/completions"
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        body = json.dumps({
            "model": self.model,
            "temperature": self.temperature,
            "messages": [
                {"role": "system", "content":
                    "你是多智能体系统评测的裁判。请严格按 rubric 打分，"
                    "只输出一个 0 到 100 的整数分数，不要输出其他内容。"},
                {"role": "user", "content": prompt},
            ],
        }, ensure_ascii=False)
        return url, headers, body

    @staticmethod
    def _parse_score(text: str) -> float:
        m = re.search(r"\d+(?:\.\d+)?", text or "")
        if not m:
            raise ValueError(f"Judge 回复中未找到分数: {text!r}")
        return max(0.0, min(100.0, float(m.group())))

    async def score(self, prompt: str) -> float:
        url, headers, body = self._build_request(prompt)
        resp = await asyncio.to_thread(self.transport, "POST", url, headers, body)
        content = resp["choices"][0]["message"]["content"]
        return self._parse_score(content)


def build_judge(backend: str, model: str = "", api_base: str = "",
                api_key: str = "") -> Any:
    """按 CLI 参数构建 Judge 后端。backend: mock | api。"""
    if backend == "mock":
        return RubricMockJudge()
    if backend == "api":
        if not api_base or not model:
            raise SystemExit("--judge api 需要 --api-base 与 --model")
        return OpenAICompatibleJudge(api_base, model, api_key)
    raise SystemExit(f"未知 judge 后端: {backend}（可选 mock / api）")


# ---------- 提示词结构解析（Mock Judge 与评测器共享的稳定格式） ----------

_ASSIGN_RE = re.compile(r"指派\|\s*(.+?)\s*\|\s*(.+?)\s*$", re.MULTILINE)
_ROLES_RE = re.compile(r"角色列表\|\s*(.+?)\s*$", re.MULTILINE)


def _parse_assignments(prompt: str) -> list[tuple[str, str]]:
    """从结构化指派表解析 (角色, 子任务) 对。"""
    return [(m.group(1), m.group(2)) for m in _ASSIGN_RE.finditer(prompt)]


def _count_roles(prompt: str) -> int:
    m = _ROLES_RE.search(prompt)
    if not m:
        return 0
    return len([x for x in m.group(1).split(",") if x.strip()])
