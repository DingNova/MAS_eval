"""P0-5 信创复测统计逻辑测试（纯函数，无网络）。

Seam：experiments/xinchuang_stats.compare_results —— 多后端评测结果的
对比表生成（指标 × 后端矩阵、相对基线的 Δ、偏差分级）。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "experiments"))

from xinchuang_stats import compare_results, verdict_of  # noqa: E402


def _result(scores: dict) -> dict:
    return {"scores": scores, "not_evaluated": []}


def test_verdict_thresholds():
    """偏差分级：|Δ|<=2 一致；<=5 可接受；>5 显著。"""
    assert verdict_of(0.0) == "一致"
    assert verdict_of(-1.99) == "一致"
    assert verdict_of(2.01) == "可接受偏差"
    assert verdict_of(-5.0) == "可接受偏差"
    assert verdict_of(5.01) == "显著偏差"
    assert verdict_of(-30.0) == "显著偏差"


def test_compare_produces_metric_by_backend_matrix():
    results = {
        "baseline": _result({"TDR": 60.0, "ETS": 33.33, "SCS": 100.0}),
        "qwen-local": _result({"TDR": 75.0, "ETS": 33.33, "SCS": 100.0}),
    }
    cmp = compare_results(results, baseline_name="baseline")
    codes = [row["code"] for row in cmp["metrics"]]
    assert codes == ["TDR", "ETS", "SCS"]
    tdr = cmp["metrics"][0]
    assert tdr["values"] == {"baseline": 60.0, "qwen-local": 75.0}
    assert tdr["delta"]["qwen-local"] == 15.0
    assert tdr["verdict"]["qwen-local"] == "显著偏差"


def test_compare_handles_not_evaluated_and_missing_metric():
    """某后端缺少某指标（如未评 SIS）时，value=None、delta=None、判定=未评测。"""
    results = {
        "baseline": _result({"SIS": 80.0, "TDR": 60.0}),
        "mock-only": _result({"TDR": 61.0}),
    }
    cmp = compare_results(results, baseline_name="baseline")
    sis = next(r for r in cmp["metrics"] if r["code"] == "SIS")
    assert sis["values"]["mock-only"] is None
    assert sis["delta"]["mock-only"] is None
    assert sis["verdict"]["mock-only"] == "未评测"


def test_compare_ignores_baseline_itself_in_delta():
    results = {
        "baseline": _result({"TDR": 60.0}),
        "glm-cloud": _result({"TDR": 58.5}),
    }
    cmp = compare_results(results, baseline_name="baseline")
    tdr = cmp["metrics"][0]
    assert "baseline" not in tdr["delta"]
    assert tdr["verdict"]["glm-cloud"] == "一致"


def test_compare_rounds_and_keeps_backend_order():
    results = {
        "baseline": _result({"TDR": 60.0}),
        "b-backend": _result({"TDR": 61.234}),
        "a-backend": _result({"TDR": 60.789}),
    }
    cmp = compare_results(results, baseline_name="baseline")
    tdr = cmp["metrics"][0]
    assert tdr["delta"]["b-backend"] == 1.23
    assert tdr["delta"]["a-backend"] == 0.79
    assert list(tdr["values"]) == ["baseline", "b-backend", "a-backend"]
