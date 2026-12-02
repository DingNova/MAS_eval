"""P0-5 国产/信创复测：同一评测工作负载 × 多模型后端的对比跑分。

核心价值（对应简历声称"全指标经国产 Judge/Embedding 信创环境复测验证"）：
同一份评测输入，分别用基线后端与若干国产模型后端跑全量指标，
输出逐指标的偏差对比表（|Δ|≤2 一致 / ≤5 可接受 / >5 显著），
构成"协议注入架构使 Judge/Embedding 整体替换即可完成信创适配验证"的实测证据。

运行入口：
  # 离线冒烟（默认：基线 + mock 后端，无网络）
  python experiments/xinchuang_retest.py

  # 本地信创路径（先 ollama pull qwen2.5:14b bge-m3）
  python experiments/xinchuang_retest.py --only qwen-ollama-local --trace
  python experiments/xinchuang_retest.py --only qwen-ollama-local          # 黑盒 L1 模式

  # 云端国产 API（先设置对应环境变量，见 docs/信创复测实操指南.md）
  python experiments/xinchuang_retest.py --only qwen-dashscope-cloud --trace
  python experiments/xinchuang_retest.py --all --trace                     # 能配的全跑

输出：out/xinchuang/comparison.json + comparison.md（对比矩阵 + 偏差判定），
以及每个后端的独立评测报告 out/xinchuang/<backend>/report.{json,md}。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from mas_eval.clients import (  # noqa: E402
    HashingEmbedding,
    OpenAICompatibleEmbedding,
    OpenAICompatibleJudge,
    RubricMockJudge,
)
from mas_eval.harness import load_run_record  # noqa: E402
from mas_eval.ingest import load_schema, load_tasks, load_trace  # noqa: E402
from mas_eval.pipeline import evaluate_record, run_evaluation  # noqa: E402
from xinchuang_stats import compare_results, render_markdown  # noqa: E402

DEFAULT_CONFIG = Path(__file__).resolve().parent / "backends.yaml"


# ---------------- 后端构建 ----------------

def _env_key(api_key_env: str) -> str:
    """从环境变量读取 API Key；声明了 env 名但未设置时显式报错。"""
    if not api_key_env:
        return ""
    key = os.environ.get(api_key_env, "")
    if not key:
        raise RuntimeError(f"环境变量 {api_key_env} 未设置（云端后端需要 API Key）")
    return key


def _build_judge(cfg: dict):
    backend = cfg.get("backend", "api")
    if backend == "mock":
        return RubricMockJudge()
    return OpenAICompatibleJudge(
        cfg["api_base"], cfg["model"], api_key=_env_key(cfg.get("api_key_env", ""))
    )


def _build_embedder(cfg: dict):
    backend = cfg.get("backend", "api")
    if backend == "hashing":
        return HashingEmbedding()
    return OpenAICompatibleEmbedding(
        cfg["api_base"], cfg["model"], api_key=_env_key(cfg.get("api_key_env", ""))
    )


def select_backends(config: dict, only: str, run_all: bool) -> list[dict]:
    """按 --only / --all / 默认（离线冒烟）选择后端条目。"""
    entries = [b for b in config.get("backends", []) if b.get("enabled", True)]
    if only:
        chosen = [b for b in entries if b["name"] == only]
        if not chosen:
            names = ", ".join(b["name"] for b in entries)
            raise SystemExit(f"未找到后端 {only!r}。可选：{names}")
        return chosen
    if run_all:
        return entries
    # 默认：仅离线后端（无 api 段或 backend=mock/hashing）
    def _offline(seg: dict | None) -> bool:
        return not seg or seg.get("backend", "mock") != "api"

    return [
        b for b in entries
        if _offline(b.get("judge")) and _offline(b.get("embedding"))
    ]


# ---------------- 工作负载 ----------------

async def run_workload(entry: dict, args, out_root: Path) -> dict:
    """对单个后端执行评测工作负载，返回聚合结果（含元信息）。"""
    name = entry["name"]
    out_dir = out_root / name
    out_dir.mkdir(parents=True, exist_ok=True)
    if not args.trace and entry.get("embedding"):
        print(f"[note] {name}: 黑盒 RunRecord 模式不评 M2 SIS，"
              "embedding 段不生效（需要测 Embedding 请加 --trace）")
    judge = _build_judge(entry["judge"]) if entry.get("judge") else None
    embedder = _build_embedder(entry["embedding"]) if entry.get("embedding") \
        else None

    if args.trace:
        if embedder is None:
            embedder = HashingEmbedding()
        if judge is None:
            judge = RubricMockJudge()
        result = await run_evaluation(
            args.trace, args.schema, args.tasks, out_dir=out_dir,
            embedder=embedder, judge=judge,
        )
    else:
        record = load_run_record(args.run_record)
        tasks = await load_tasks(args.tasks)
        result = await evaluate_record(record, tasks, out_dir=out_dir, judge=judge)
    result["backend"] = name
    result["backend_desc"] = entry.get("desc", "")
    return result


# ---------------- 主流程 ----------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="MAS-Eval P0-5：国产/信创模型复测对比跑分")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG),
                        help="后端矩阵配置 YAML（默认 experiments/backends.yaml）")
    parser.add_argument("--only", default="",
                        help="只跑指定后端（name，如 qwen-ollama-local）")
    parser.add_argument("--all", action="store_true",
                        help="尝试配置中的全部后端（缺 API Key 的自动跳过）")
    parser.add_argument("--trace", default="",
                        help="L2 完整 trace 模式（评测 M1/M2；缺省为黑盒 RunRecord 模式）")
    parser.add_argument("--schema", default=str(ROOT / "examples" / "schema.json"))
    parser.add_argument("--tasks", default=str(ROOT / "examples" / "tasks.yaml"))
    parser.add_argument("--run-record",
                        default=str(ROOT / "examples" / "TencentWorkbuddy_T1.yaml"),
                        help="黑盒 RunRecord（L0/L1 模式，默认 WorkBuddy 实测数据）")
    parser.add_argument("--out", default=str(ROOT / "out" / "xinchuang"))
    parser.add_argument("--baseline", default="baseline-mock",
                        help="基线后端名（对比分母）")
    args = parser.parse_args()

    config = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    entries = select_backends(config, args.only, args.all)
    baseline_cfg = config.get("baseline", {})
    baseline_name = args.baseline or baseline_cfg.get("name", "baseline-mock")

    # 基线固定为离线确定性后端（可复现的分母）
    results: dict[str, dict] = {}
    skipped: list[tuple[str, str]] = []
    baseline_entry = {
        "name": baseline_name,
        "desc": baseline_cfg.get("desc", "离线确定性基线"),
        "judge": {"backend": "mock"},
        "embedding": {"backend": "hashing"} if args.trace else None,
    }
    entries = [baseline_entry] + [e for e in entries if e["name"] != baseline_name]

    out_root = Path(args.out)
    timings: dict[str, float] = {}
    for entry in entries:
        name = entry["name"]
        t0 = time.perf_counter()
        try:
            result = asyncio.run(run_workload(entry, args, out_root))
            results[name] = result
            elapsed = time.perf_counter() - t0
            timings[name] = round(elapsed, 2)
            scores = ", ".join(
                f"{k}={v:.1f}" for k, v in result.get("scores", {}).items()
            )
            print(f"[OK] {name} ({elapsed:.1f}s): {scores}")
        except Exception as exc:  # noqa: BLE001 —— 单后端失败不阻断整体复测
            skipped.append((name, str(exc)))
            print(f"[SKIP] {name}: {exc}")

    if len(results) < 2:
        print("\n可用后端不足 2 个（基线 + 至少 1 个国产后端），无法生成对比表。")
        print("请参考 docs/信创复测实操指南.md 配置后端后重试。")
        return

    cmp = compare_results(results, baseline_name=baseline_name)
    meta = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "mode": "trace(L2)" if args.trace else "run-record(L0/L1)",
        "timings_seconds": timings,
        "skipped": [{"backend": n, "reason": r} for n, r in skipped],
        "workload": {
            "trace": args.trace or None,
            "run_record": None if args.trace else args.run_record,
            "tasks": args.tasks,
        },
    }
    out_root.mkdir(parents=True, exist_ok=True)
    (out_root / "comparison.json").write_text(
        json.dumps({"meta": meta, **cmp}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    (out_root / "comparison.md").write_text(
        render_markdown(cmp, meta), encoding="utf-8")

    print(f"\n对比报告已生成：{out_root / 'comparison.md'}")
    print(f"基线 = {baseline_name}；判定口径：|Δ|<=2 一致 / <=5 可接受 / >5 显著")


if __name__ == "__main__":
    main()
