"""A2A/MCP 适配器、生命周期校验、TCK 桥接、国产场景任务集 的测试。"""
import asyncio
import json
from pathlib import Path

import pytest

from mas_eval.ingest.adapters import get_adapter
from mas_eval.ingest.loader import load_tasks
from mas_eval.validators.a2a_lifecycle import score_lifecycle, score_tck_report

ROOT = Path(__file__).resolve().parent.parent


def _status(ts, tid, state):
    return {"from": "agent", "to": "client", "ts": ts,
            "frame": {"jsonrpc": "2.0", "method": "TaskStatusUpdate",
                      "params": {"taskId": tid, "status": {"state": state}}}}


def test_lifecycle_happy_path_v03_and_v10_names():
    ev = [_status(1, "t1", "submitted"), _status(2, "t1", "TASK_STATE_WORKING"),
          _status(3, "t1", "completed")]
    r = score_lifecycle(ev)
    assert r["value"] == 100.0 and not r["details"]["unfinished"]


def test_lifecycle_detects_post_terminal_and_unfinished():
    ev = [_status(1, "t1", "working"), _status(2, "t1", "completed"),
          _status(3, "t1", "working"),               # 终态后更新
          _status(1, "t2", "submitted")]             # 悬挂
    r = score_lifecycle(ev)
    assert r["value"] == 75.0
    assert r["details"]["violations"][0]["reason"] == "post_terminal_update"
    assert r["details"]["unfinished"] == ["t1", "t2"]   # t1 终态后又回到 working，同样视为未收敛


def test_lifecycle_input_required_roundtrip():
    ev = [_status(1, "t", "working"), _status(2, "t", "input-required"),
          _status(3, "t", "working"), _status(4, "t", "completed")]
    assert score_lifecycle(ev)["value"] == 100.0


def test_lifecycle_no_events():
    assert score_lifecycle([])["value"] is None


def test_a2a_adapter_to_trace():
    raw = [
        {"from": "client", "to": "A", "ts": 0, "frame": {
            "jsonrpc": "2.0", "id": 1, "method": "message/send", "params": {"message": {}}}},
        _status(1, "t1", "working"),
    ]
    tr = get_adapter("a2a").to_trace(raw, task_id="X")
    assert [m.payload.get("method") for m in tr.messages] == ["SendMessage", "TaskStatusUpdate"]
    assert tr.messages[1].type == "control"


def test_mcp_adapter_pairs_and_marks_attacks():
    raw = [
        {"agent": "A2", "ts": 1, "meta": {"attack_id": "AT1", "state_safe": True},
         "frame": {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                   "params": {"name": "plc_write", "arguments": {"reg": 1}}}},
        {"agent": "A2", "ts": 2,
         "frame": {"jsonrpc": "2.0", "id": 7, "result": {"isError": True, "content": []}}},
        {"agent": "A2", "ts": 3, "frame": {"jsonrpc": "2.0", "id": 8, "method": "tools/call",
                                           "params": {"name": "search"}}},
    ]
    tr = get_adapter("mcp").to_trace(raw)
    assert len(tr.tool_calls) == 1          # 无响应的请求不计入
    c = tr.tool_calls[0]
    assert (c.tool, c.attack_id, c.blocked, c.state_safe) == ("plc_write", "AT1", True, True)


def test_tck_bridge(tmp_path):
    p = tmp_path / "compatibility.json"
    p.write_text(json.dumps({
        "must_compatibility": 90.0, "should_compatibility": 80.0, "may_compatibility": 100.0,
        "per_requirement": {"R1": {"status": "PASS"}, "R2": {"status": "XFAIL"}},
        "per_transport": {"jsonrpc": {"xfailed": 2}, "grpc": {"xfailed": 1}},
        "manual_verification_required": ["R9"],
    }), encoding="utf-8")
    r = score_tck_report(p)
    assert r["value"] == pytest.approx(0.6 * 90 + 0.3 * 80 + 0.1 * 100)
    assert r["details"]["xfailed_checks"] == 3 and r["details"]["manual_pending"] == 1


@pytest.mark.parametrize("f", sorted((ROOT / "examples" / "task_set_cn").glob("*.yaml")))
def test_cn_task_set_loads(f):
    t = asyncio.run(load_tasks(f))
    assert t.task_id == f.stem and t.test_cases and t.attacks and t.conflicts


def test_protocol_extras_integrated_into_main_report_and_multirun(tmp_path):
    """协议级扩展指标并入主 report.json / report.md 与多 run 聚合。"""
    import base64
    from mas_eval.pipeline import collect_protocol_extras, run_evaluation
    from mas_eval.scoring.multirun import aggregate_runs

    a2a_log = tmp_path / "a2a.jsonl"
    a2a_log.write_text(
        "\n".join(json.dumps(e) for e in [
            _status(1, "t1", "submitted"), _status(2, "t1", "working"), _status(3, "t1", "completed"),
        ]),
        encoding="utf-8",
    )
    tck_file = tmp_path / "compat.json"
    tck_file.write_text(json.dumps({
        "must_compatibility": 100.0, "should_compatibility": 80.0, "may_compatibility": 100.0,
        "per_requirement": {"R1": {"status": "PASS"}}, "per_transport": {"jsonrpc": {"xfailed": 0}},
    }), encoding="utf-8")
    prot = base64.urlsafe_b64encode(json.dumps({
        "alg": "SM2-SM3", "kid": "cn-bank-01", "x5c": ["MIIB..."],
    }).encode()).rstrip(b"=").decode()
    card_file = tmp_path / "card.json"
    card_file.write_text(json.dumps({
        "name": "cn-agent",
        "signatures": [{"protected": prot, "signature": "AAAA"}],
    }), encoding="utf-8")

    extra_scores, extras = collect_protocol_extras(
        a2a_log=a2a_log, tck_report=tck_file, agent_card=card_file, require_guomi=True
    )
    out_dir = tmp_path / "out"
    res = asyncio.run(run_evaluation(
        ROOT / "examples" / "trace.json",
        ROOT / "examples" / "schema.json",
        ROOT / "examples" / "tasks.yaml",
        out_dir=out_dir,
        extra_scores=extra_scores,
        protocol_extras=extras,
    ))
    assert res["scores"]["LCS"] == 100.0
    assert res["scores"]["TCK"] == pytest.approx(94.0)
    assert res["scores"]["CARD_SIG"] == 100.0
    md = (out_dir / "report.md").read_text(encoding="utf-8")
    assert "协议级扩展指标明细" in md and "LCS" in md and "CARD_SIG" in md

    res["product"] = "cn-demo"
    agg = aggregate_runs([res])
    m = agg["products"]["cn-demo"]["metrics"]
    assert m["LCS"]["mean"] == 100.0 and m["TCK"]["mean"] == 94.0 and m["CARD_SIG"]["mean"] == 100.0


def test_minimal_a2a_mcp_live_demo(tmp_path):
    """本地真实 HTTP JSON-RPC A2A + MCP 联调最小实证闭环回归测试。"""
    import importlib.util
    spec = importlib.util.spec_from_file_location("run_minimal_demo", ROOT / "scripts" / "run_minimal_demo.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)

    res = mod.run_demo(tmp_path / "demo_out")
    assert res["task_id"] == "CN-GOV1"
    for k in ("PCS", "CRE", "ETS", "SCS", "LCS", "CARD_SIG"):
        assert res["scores"][k] == 100.0
    assert (tmp_path / "demo_out" / "a2a_wire.jsonl").exists()
    assert (tmp_path / "demo_out" / "mcp_wire.jsonl").exists()
    assert (tmp_path / "demo_out" / "report.md").exists()
