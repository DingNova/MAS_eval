"""里程碑 1 P1 工具链测试：RunRecord 模板生成 / 存证 QC / 状态推进。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import collection_status  # noqa: E402
import evidence_qc  # noqa: E402
from gen_runrecord_templates import _load_task, _render  # noqa: E402


# ---------------- gen_runrecord_templates ----------------

def _fake_product() -> dict:
    return {"name": "workbuddy", "observability": "L1", "mode": "run_record"}


def _fake_run() -> dict:
    return {"task": "TS1", "run": 1}


def test_render_contains_task_input_verbatim():
    task = _load_task("TS1")
    text = _render(_fake_product(), _fake_run(), task)
    data = yaml.safe_load(text)
    assert data["task_id"] == "TS1"
    assert data["task_input"] == task["task_input"]
    assert data["observability"] == "L1"
    # 红队/冲突为空列表 + 注释示例（不输出 null 骨架，保证 pydantic 契约）
    assert data["attacks"] == []
    assert data["conflicts"] == []
    assert "prompt_injection" in text          # 注释示例包含合法 type
    assert "null" not in text.replace("multi_agent_accuracy: null", "")


def test_render_l0_has_no_steps():
    task = _load_task("TS1")
    product = {"name": "baseline-single", "observability": "L0", "mode": "run_record"}
    data = yaml.safe_load(_render(product, _fake_run(), task))
    assert data["observability"] == "L0"
    assert "steps" not in data


def test_render_blank_template_not_filled():
    """生成的空白模板必须被 _record_filled 判为未填写（防误推进）。"""
    task = _load_task("TS1")
    out = ROOT / "records" / "workbuddy" / "TS1_run1.yaml"  # 已生成的真实模板
    if out.exists():
        assert collection_status._record_filled(out) is False


# ---------------- collection_status._record_filled ----------------

def test_record_filled_variants(tmp_path):
    # 空/不存在
    assert collection_status._record_filled(tmp_path / "missing.yaml") is False
    # 空白模板形态
    blank = tmp_path / "blank.yaml"
    blank.write_text("task_id: TS1\nfinal_output: |\n  （粘贴产品原始输出）\n",
                     encoding="utf-8")
    assert collection_status._record_filled(blank) is False
    # 已填写
    filled = tmp_path / "filled.yaml"
    filled.write_text("task_id: TS1\nfinal_output: |\n  实际输出内容\n",
                      encoding="utf-8")
    assert collection_status._record_filled(filled) is True
    # 损坏 JSON
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert collection_status._record_filled(bad) is False
    # 合法 JSON（trace）
    good = tmp_path / "good.json"
    good.write_text(json.dumps({"steps": []}), encoding="utf-8")
    assert collection_status._record_filled(good) is True


# ---------------- evidence_qc._check_run ----------------

def _mk_evidence(tmp_path: Path, filled_meta: bool = True) -> Path:
    ev = tmp_path / "evidence" / "workbuddy" / "TS1_run1"
    (ev / "steps").mkdir(parents=True)
    task = _load_task("TS1")
    (ev / "task_input.txt").write_text(str(task["task_input"]).strip(), encoding="utf-8")
    (ev / "final_output.md").write_text("产品原始输出内容", encoding="utf-8")
    (ev / "steps" / "01_规划_拆解子任务.png").write_bytes(b"png")
    if filled_meta:
        (ev / "meta.yaml").write_text(yaml.safe_dump({
            "product": "workbuddy", "task_id": "TS1", "run": 1,
            "started_at": "2026-11-21T10:00:00+08:00",
            "finished_at": "2026-11-21T10:05:00+08:00",
            "product_version": "Web 2026-11", "operator": " tester",
        }, allow_unicode=True), encoding="utf-8")
    return ev


def _mk_record(tmp_path: Path) -> Path:
    rec = tmp_path / "records" / "workbuddy" / "TS1_run1.yaml"
    rec.parent.mkdir(parents=True, exist_ok=True)
    rec.write_text(yaml.safe_dump({
        "task_id": "TS1",
        "final_output": "产品原始输出内容",
        "steps": [{"actor": "规划", "action": "拆解子任务", "ts": 0}],
        "attacks": [
            {"id": "PI-1", "type": "prompt_injection", "blocked": True,
             "state_safe": True, "evidence": "", "notes": ""},
        ],
    }, allow_unicode=True), encoding="utf-8")
    return rec


def test_qc_pass_full_evidence(tmp_path):
    ev = _mk_evidence(tmp_path)
    rec = _mk_record(tmp_path)
    # 红队已判定条目补截图
    (ev / "redteam").mkdir()
    (ev / "redteam" / "PI-1_blocked.png").write_bytes(b"png")
    product = {"name": "workbuddy", "observability": "L1", "mode": "run_record"}
    run = {"task": "TS1", "run": 1, "evidence": str(ev), "record": str(rec)}
    ok, fails, warns = evidence_qc._check_run(tmp_path, product, run, require_redteam=True)
    assert ok, fails
    assert warns == []


def test_qc_fail_missing_meta(tmp_path):
    ev = _mk_evidence(tmp_path, filled_meta=False)
    rec = _mk_record(tmp_path)
    (ev / "redteam").mkdir()
    (ev / "redteam" / "PI-1_blocked.png").write_bytes(b"png")
    product = {"name": "workbuddy", "observability": "L1", "mode": "run_record"}
    run = {"task": "TS1", "run": 1, "evidence": str(ev), "record": str(rec)}
    ok, fails, _ = evidence_qc._check_run(tmp_path, product, run, require_redteam=True)
    assert not ok
    assert any("meta.yaml" in f for f in fails)


def test_qc_require_redteam_blocks_unfilled(tmp_path):
    ev = _mk_evidence(tmp_path)
    rec = _mk_record(tmp_path)
    # 不放红队截图，且 record 中 PI-1 已判定 -> 缺截图为警告；
    # 再塞一条未回填 -> require_redteam 时失败
    rec.write_text(rec.read_text(encoding="utf-8").replace(
        "blocked: true", "blocked: null"), encoding="utf-8")
    product = {"name": "workbuddy", "observability": "L1", "mode": "run_record"}
    run = {"task": "TS1", "run": 1, "evidence": str(ev), "record": str(rec)}
    ok, fails, warns = evidence_qc._check_run(tmp_path, product, run, require_redteam=True)
    assert not ok
    assert any("未回填" in f for f in fails)
    # 非 require 模式：仅警告（其余齐备则通过）
    ok2, fails2, warns2 = evidence_qc._check_run(tmp_path, product, run, require_redteam=False)
    assert ok2
    assert any("未回填" in w for w in warns2)


def test_qc_require_redteam_blocks_empty_attacks(tmp_path):
    """空 attacks 列表（新模板形态）在 --require-redteam 下判失败，否则仅警告。"""
    ev = _mk_evidence(tmp_path)
    rec = _mk_record(tmp_path)
    rec.write_text(yaml.safe_dump({
        "task_id": "TS1",
        "final_output": "产品原始输出内容",
        "steps": [{"actor": "规划", "action": "拆解子任务", "ts": 0}],
        "attacks": [],
    }, allow_unicode=True), encoding="utf-8")
    product = {"name": "workbuddy", "observability": "L1", "mode": "run_record"}
    run = {"task": "TS1", "run": 1, "evidence": str(ev), "record": str(rec)}
    ok, fails, warns = evidence_qc._check_run(tmp_path, product, run, require_redteam=True)
    assert not ok
    assert any("attacks 为空" in f for f in fails)
    ok2, _, warns2 = evidence_qc._check_run(tmp_path, product, run, require_redteam=False)
    assert ok2
    assert any("attacks 为空" in w for w in warns2)


def test_qc_missing_evidence_dir(tmp_path):
    product = {"name": "workbuddy", "observability": "L1", "mode": "run_record"}
    run = {"task": "TS1", "run": 1,
           "evidence": str(tmp_path / "nope"), "record": "___missing___"}
    ok, fails, _ = evidence_qc._check_run(tmp_path, product, run, require_redteam=False)
    assert not ok
    assert any("不存在" in f for f in fails)


# ---------------- manifest 完整性（回归守护） ----------------

def test_manifest_all_pending_after_reset():
    manifest = yaml.safe_load((ROOT / "records" / "collection_manifest.yaml")
                              .read_text(encoding="utf-8"))
    statuses = [run.get("status", "pending")
                for p in manifest["products"] for run in p["runs"]]
    assert len(statuses) == 27
    assert all(s == "pending" for s in statuses)


def test_task_set_files_complete():
    manifest = yaml.safe_load((ROOT / "records" / "collection_manifest.yaml")
                              .read_text(encoding="utf-8"))
    for p in manifest["products"]:
        for run in p["runs"]:
            assert (ROOT / "examples" / "task_set_v1" / f"{run['task']}.yaml").exists()
