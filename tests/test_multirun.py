"""多 run 聚合与正式报告的回归测试。"""
import pytest

from mas_eval.scoring import aggregate_runs
from mas_eval.report import write_formal_report


def _run(task_id: str, product: str, scores: dict, obs: str = "L1",
         layers: dict | None = None) -> dict:
    return {
        "task_id": task_id,
        "product": product,
        "observability": obs,
        "scores": scores,
        "not_evaluated": [c for c in ["PCS", "SIS", "TDR", "CRE", "CSG", "ETS", "SCS"]
                          if c not in scores],
        "layer_summary": layers or {},
    }


def test_aggregate_basic_mean_std():
    runs = [
        _run("T1", "prod-a", {"ETS": 80.0, "SCS": 100.0}),
        _run("T1", "prod-a", {"ETS": 60.0, "SCS": 100.0}),
    ]
    agg = aggregate_runs(runs)
    p = agg["products"]["prod-a"]
    assert p["n_runs"] == 2
    # ETS: mean 70, 样本标准差 sqrt(200/1) ≈ 14.14
    assert p["metrics"]["ETS"]["mean"] == pytest.approx(70.0)
    assert p["metrics"]["ETS"]["std"] == pytest.approx(14.14, abs=0.01)
    assert p["metrics"]["ETS"]["n"] == 2
    assert p["metrics"]["ETS"]["coverage"] == pytest.approx(1.0)
    # 单值指标 std=0
    assert p["metrics"]["SCS"]["std"] == 0.0
    # 未评测 = 所有 run 都没有的指标
    assert set(p["not_evaluated"]) == {"PCS", "SIS", "TDR", "CRE", "CSG"}


def test_aggregate_partial_coverage():
    runs = [
        _run("T1", "prod-a", {"ETS": 50.0}),
        _run("T2", "prod-a", {}),   # 该 run 无任何指标
    ]
    agg = aggregate_runs(runs)
    p = agg["products"]["prod-a"]
    assert p["metrics"]["ETS"]["n"] == 1
    assert p["metrics"]["ETS"]["coverage"] == pytest.approx(0.5)
    # 无任何指标的 run 的 task 仍计入 per_task
    assert "T2" in p["per_task"]
    assert p["per_task"]["T2"]["scores"] == {}


def test_aggregate_groups_products():
    runs = [
        _run("T1", "prod-a", {"ETS": 70.0}),
        _run("T1", "prod-b", {"ETS": 90.0}),
    ]
    agg = aggregate_runs(runs)
    assert agg["total_products"] == 2
    assert agg["products"]["prod-a"]["metrics"]["ETS"]["mean"] == 70.0
    assert agg["products"]["prod-b"]["metrics"]["ETS"]["mean"] == 90.0


def test_formal_report_smoke(tmp_path):
    runs = [
        _run("T1", "prod-a", {"ETS": 80.0, "SCS": 100.0},
             layers={"architecture": None, "coordination": None,
                     "trustworthy": 90.0}),
        _run("T1", "prod-a", {"ETS": 60.0, "SCS": 80.0},
             layers={"architecture": None, "coordination": None,
                     "trustworthy": 70.0}),
        _run("T1", "prod-b", {"ETS": 95.0, "SCS": 100.0, "CRE": 60.0},
             obs="L2", layers={"architecture": None, "coordination": 60.0,
                               "trustworthy": 97.5}),
    ]
    agg = aggregate_runs(runs)
    out = tmp_path / "report_formal.md"
    write_formal_report(agg, {"title": "冒烟测试报告", "date": "2026-11-21",
                              "judge_desc": "mock"},
                        out, kappa_path=tmp_path / "no_such_kappa.md")
    text = out.read_text(encoding="utf-8")
    # 结构完整：10 个章节
    for section in ("评测概要", "执行摘要", "指标得分", "分任务明细", "层级汇总",
                    "雷达图", "裁判校准", "数据与存证", "局限性", "标准预研建议"):
        assert section in text
    # 均值±标准差格式
    assert "70.00 ± 14.14" in text
    # κ 未完成占位
    assert "待完成" in text
    # 产品均值雷达（JSON 附录含两产品）
    assert "prod-a" in text and "prod-b" in text


def test_formal_report_with_kappa(tmp_path):
    runs = [_run("T1", "prod-a", {"ETS": 70.0})]
    agg = aggregate_runs(runs)
    kappa = tmp_path / "kappa.md"
    kappa.write_text("| 指标 | κ | QWK |\n|---|---|---|\n| TDR | 0.62 | 0.71 |\n",
                     encoding="utf-8")
    out = tmp_path / "r.md"
    write_formal_report(agg, {}, out, kappa_path=kappa)
    text = out.read_text(encoding="utf-8")
    assert "0.62" in text and "kappa.md" in text
    assert "待完成" not in text
