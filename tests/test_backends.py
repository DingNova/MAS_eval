"""P0 后端与实验统计测试：Embedding / Judge / κ / bootstrap CI。

运行：python -m pytest tests/test_backends.py -v
覆盖：
- HashingEmbedding 确定性与相似度单调性（M2 离线通道）
- OpenAICompatibleEmbedding 请求构造与响应解析（transport 注入，无网络）
- RubricMockJudge 角色匹配矩阵确定性（M3 Mock 通道）
- OpenAICompatibleJudge 分数解析（含思维链后置分数）
- 端到端：注入 hashing + mock 后端后 7/7 指标全量产出
- kappa_stats 与 gain_stats 的公式级校验
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "experiments"))

from mas_eval.clients import (
    HashingEmbedding,
    OpenAICompatibleEmbedding,
    OpenAICompatibleJudge,
    RubricMockJudge,
)
from mas_eval.evaluators.semantic_eval import cosine
from kappa_stats import bin_score, cohen_kappa, mae, quadratic_weighted_kappa
from gain_stats import bootstrap_csg_ci, csg

def run(coro):
    return asyncio.run(coro)


# ---------- HashingEmbedding（M2 hashing 通道） ----------

def test_hashing_deterministic():
    e = HashingEmbedding(dim=128)
    v1 = run(e.embed("检索 Q3 财报数据"))
    v2 = run(e.embed("检索 Q3 财报数据"))
    assert v1 == v2 and abs(sum(x * x for x in v1) - 1.0) < 1e-6


def test_hashing_similarity_monotonic():
    e = HashingEmbedding(dim=256)
    a = run(e.embed("检索 2026 年新能源汽车销量数据"))
    near = run(e.embed("检索 2026 年新能源汽车销量与渗透率数据"))
    far = run(e.embed("撰写一份现代诗")
              )
    assert cosine(a, near) > cosine(a, far)


def test_hashing_zero_text():
    e = HashingEmbedding(dim=64)
    v = run(e.embed(""))
    assert all(x == 0.0 for x in v)


# ---------- OpenAICompatibleEmbedding（transport 注入，无网络） ----------

def test_embedding_request_and_parse():
    captured = {}

    def fake_transport(method, url, headers, body):
        captured.update(method=method, url=url, headers=headers, body=body)
        return {"data": [{"embedding": [0.1, 0.2, 0.3]}]}

    client = OpenAICompatibleEmbedding(
        "http://localhost:11434/v1", "bge-m3", api_key="sk-x",
        transport=fake_transport)
    vec = run(client.embed("hello"))
    assert vec == [0.1, 0.2, 0.3]
    assert captured["method"] == "POST"
    assert captured["url"] == "http://localhost:11434/v1/embeddings"
    assert captured["headers"]["Authorization"] == "Bearer sk-x"
    assert '"input": "hello"' in captured["body"]


# ---------- RubricMockJudge（M3 mock 通道） ----------

PROMPT_HIT = (
    "角色列表| A1(planner), A2(researcher), A3(writer)\n"
    "指派| A2(researcher) | 检索 Q3 财报披露数据并结构化返回\n"
)
PROMPT_MISS = (
    "角色列表| A1(coder), A2(writer)\n"
    "指派| A1(coder) | 创作一首关于春天的现代诗\n"
)
PROMPT_CROSS = (
    "角色列表| A1(researcher), A2(writer)\n"
    "指派| A1(researcher) | 撰写面向客户的摘要\n"
)


def test_mock_judge_matching_matrix():
    j = RubricMockJudge()
    assert run(j.score(PROMPT_HIT)) == 90.0    # 专长匹配
    assert run(j.score(PROMPT_MISS)) == 30.0   # 完全无关
    assert run(j.score(PROMPT_CROSS)) == 60.0  # 命中他人 lexicon，疑似错配


def test_mock_judge_unparseable_returns_neutral():
    j = RubricMockJudge()
    assert run(j.score("没有任何结构化指派的自由文本")) == 50.0


def test_mock_judge_deterministic():
    j = RubricMockJudge()
    assert run(j.score(PROMPT_HIT)) == run(j.score(PROMPT_HIT))


# ---------- OpenAICompatibleJudge（解析逻辑） ----------

def test_judge_score_parsing():
    assert OpenAICompatibleJudge._parse_score("85") == 85.0
    assert OpenAICompatibleJudge._parse_score("分数：85/100") == 85.0
    assert OpenAICompatibleJudge._parse_score("分析过程…… 最终分数：72") == 72.0
    assert OpenAICompatibleJudge._parse_score("120") == 100.0  # 截断到 100


def test_judge_transport_end_to_end():
    def fake_transport(method, url, headers, body):
        assert '"temperature": 0.0' in body
        return {"choices": [{"message": {"content": "最终分数：88"}}]}

    j = OpenAICompatibleJudge("http://x/v1", "qwen", transport=fake_transport)
    assert run(j.score("请打分")) == 88.0


# ---------- 端到端：注入后端后 7/7 指标全量 ----------

def test_end_to_end_all_metrics(tmp_path):
    from mas_eval.pipeline import run_evaluation
    EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
    result = run(run_evaluation(
        EXAMPLES / "trace.json", EXAMPLES / "schema.json",
        EXAMPLES / "tasks.yaml", out_dir=tmp_path,
        embedder=HashingEmbedding(), judge=RubricMockJudge(),
        multi_agent_accuracy=0.85,
    ))
    assert result["not_evaluated"] == []
    assert set(result["scores"]) == {"PCS", "SIS", "TDR", "CRE", "CSG", "ETS", "SCS"}
    assert all(0.0 <= v <= 100.0 for v in result["scores"].values())
    assert result["layer_summary"]["architecture"] is not None


# ---------- kappa_stats ----------

def test_bin_score_bands():
    assert bin_score(10) == 0
    assert bin_score(40) == 1
    assert bin_score(65) == 2
    assert bin_score(80) == 3
    assert bin_score(95) == 4


def test_cohen_kappa_perfect_and_known():
    assert abs(cohen_kappa([0, 1, 2], [0, 1, 2]) - 1.0) < 1e-9
    # 经典手算用例：n=10，po=0.8
    a = [0, 0, 1, 1, 2, 2, 0, 1, 2, 2]
    b = [0, 0, 1, 1, 2, 2, 0, 1, 2, 0]
    k = cohen_kappa(a, b)
    assert 0.6 < k < 0.9


def test_quadratic_weighted_kappa_monotonic():
    a = [0, 1, 2, 3, 4] * 4
    near = [1, 2, 3, 4, 0] * 4      # 相邻错一档
    far = [4, 3, 2, 1, 0] * 4       # 完全颠倒
    qwk_near = quadratic_weighted_kappa(a, near)
    qwk_far = quadratic_weighted_kappa(a, far)
    assert qwk_near > qwk_far


def test_mae():
    assert mae([80, 60], [70, 70]) == 10.0


# ---------- gain_stats ----------

def test_csg_formula_and_sign():
    assert abs(csg(0.85, 0.70) - 150 / 7) < 1e-9
    assert csg(0.60, 0.70) < 0           # 负增益不被截断
    assert csg(0.5, 0.0) == 0.0


def test_bootstrap_ci_small_n():
    r = bootstrap_csg_ci([0.85], [0.70])
    assert r["n"] == 1 and r["ci_low"] is None and r["ci_high"] is None


def test_bootstrap_ci_positive_gain():
    multi = [0.85, 0.83, 0.86, 0.84, 0.85]
    single = [0.70, 0.72, 0.69, 0.71, 0.70]
    r = bootstrap_csg_ci(multi, single, iters=500, seed=7)
    assert r["ci_low"] < r["mean"] < r["ci_high"]
    assert r["ci_low"] > 0               # 强信号下 CI 不跨零


def test_bootstrap_ci_reproducible():
    multi, single = [0.8] * 5, [0.7] * 5
    r1 = bootstrap_csg_ci(multi, single, seed=42)
    r2 = bootstrap_csg_ci(multi, single, seed=42)
    assert r1 == r2
