"""MAS-Eval CLI 入口。

用法：
    python main.py                                  # 评测 examples/TencentWorkbuddy_T1.yaml（默认）
    python main.py --run-record examples/TencentWorkbuddy_T1.yaml --tasks examples/tasks.yaml
    python main.py --trace t.json --schema s.json --tasks tasks.yaml --out out/  # 完整 trace 模式

真实裁判（本地终端先注入 key，代码与配置中不落盘）：
    PowerShell:  $env:DEEPSEEK_API_KEY="sk-xxxxxxxx"
    bash:        export DEEPSEEK_API_KEY=sk-xxxxxxxx
    python main.py --judge api --preset deepseek

正式报告（多 run 聚合）：
    python main.py --aggregate out/runs --manifest records/collection_manifest.yaml --formal
"""
from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from mas_eval.clients import build_embedder, build_judge
from mas_eval.clients.presets import PRESETS, resolve_credentials
from mas_eval.harness import load_run_record
from mas_eval.ingest import load_tasks
from mas_eval.pipeline import collect_protocol_extras, evaluate_record, run_evaluation
from mas_eval.scoring import aggregate_runs
from mas_eval.report import write_formal_report, write_json_report

ROOT = Path(__file__).parent


def _resolve_credentials(args: argparse.Namespace) -> tuple[str, str, str]:
    """按 preset / 显式参数解析 (api_base, model, api_key)。委托共享实现。"""
    return resolve_credentials(args.preset, args.api_base, args.model,
                               args.api_key, args.api_key_env, args.judge)


def _cmd_evaluate(args: argparse.Namespace) -> dict:
    api_base, model, api_key = _resolve_credentials(args)
    embedder = build_embedder(args.embedding, args.embedding_model,
                              api_base, api_key)
    judge = build_judge(args.judge, model, api_base, api_key)
    extra_scores, protocol_extras = collect_protocol_extras(
        a2a_log=args.a2a_log,
        tck_report=args.tck_report,
        agent_card=args.agent_card,
        require_guomi=args.require_guomi,
    )

    if args.trace:
        # 完整 trace 模式（L2）：全 7 指标 + 可选协议级扩展指标
        result = asyncio.run(
            run_evaluation(args.trace, args.schema, args.tasks, out_dir=args.out,
                           embedder=embedder, judge=judge,
                           extra_scores=extra_scores,
                           protocol_extras=protocol_extras or None)
        )
    else:
        # 黑盒产品模式（L0/L1，默认）
        record = load_run_record(args.run_record)
        tasks = asyncio.run(load_tasks(args.tasks))
        result = asyncio.run(evaluate_record(record, tasks, out_dir=args.out,
                                             judge=judge,
                                             extra_scores=extra_scores,
                                             protocol_extras=protocol_extras or None))
        print(f"产品: {result.get('product', '-')}  可观测性: {result.get('observability', '-')}")

    print(f"任务: {result['task_id']}")
    for code, value in result["scores"].items():
        print(f"  {code}: {value:.2f}")
    if result.get("not_evaluated"):
        print(f"  未评测: {', '.join(result['not_evaluated'])}")
    for layer, value in result["layer_summary"].items():
        text = f"{value:.2f}" if value is not None else "未评测"
        print(f"  [{layer}] {text}")
    print(f"报告已输出至: {args.out}/report.json, report.md")
    _write_protocol_extra_file(args.out, protocol_extras)
    return result


def _write_protocol_extra_file(out_dir: str | Path, extras: dict) -> None:
    """兼容输出 protocol_extra.json 供外部脚本直接读取。"""
    if not extras:
        return
    import json
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "protocol_extra.json").write_text(
        json.dumps(extras, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"协议级指标明细已同步至: {out / 'protocol_extra.json'}")


def _cmd_aggregate(args: argparse.Namespace) -> None:
    """扫描 --aggregate 目录下所有 */report.json，聚合并输出正式报告。"""
    root = Path(args.aggregate)
    if not root.exists():
        raise SystemExit(f"--aggregate 目录不存在: {root}")
    report_files = sorted(root.glob("*/report.json"))
    if not report_files:
        raise SystemExit(f"在 {root} 下未找到任何 */report.json（每条 run 一个子目录）")

    results = []
    for rf in report_files:
        import json
        results.append(json.loads(rf.read_text(encoding="utf-8")))
    print(f"已加载 {len(results)} 份单 run 结果")

    agg = aggregate_runs(results)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    write_json_report(agg, out / "aggregate.json")

    # 元数据：优先取 manifest 的 report_meta 段
    meta: dict = {}
    if args.manifest and Path(args.manifest).exists():
        import yaml
        manifest = yaml.safe_load(Path(args.manifest).read_text(encoding="utf-8"))
        meta = manifest.get("report_meta", {}) or {}
    meta.setdefault("manifest_path", args.manifest)
    if not meta.get("date"):
        from datetime import date
        meta["date"] = date.today().isoformat()

    kappa_path = meta.get("kappa_ref") or ROOT / "out" / "kappa" / "kappa.md"
    write_formal_report(agg, meta, out / "report_formal.md", kappa_path=kappa_path)
    print(f"正式报告已输出至: {out / 'report_formal.md'}")
    for name, p in agg["products"].items():
        print(f"  {name}: {p['n_runs']} runs / {p['n_tasks']} tasks")


def main() -> None:
    parser = argparse.ArgumentParser(description="MAS-Eval v0.1 多智能体系统评测工具")
    parser.add_argument("--aggregate", default=None,
                        help="正式报告模式：扫描该目录下 */report.json 做多 run 聚合")
    parser.add_argument("--manifest", default=str(ROOT / "records" / "collection_manifest.yaml"),
                        help="取数矩阵 manifest 路径（正式报告元数据来源）")
    parser.add_argument("--formal", action="store_true",
                        help="与 --aggregate 配合：输出正式报告 report_formal.md")
    parser.add_argument("--trace", default=None,
                        help="完整 trace.json 路径（L2 模式，与 --run-record 二选一）")
    parser.add_argument("--schema", default=str(ROOT / "examples" / "schema.json"))
    parser.add_argument("--tasks", default=str(ROOT / "examples" / "tasks.yaml"))
    parser.add_argument("--run-record",
                        default=str(ROOT / "examples" / "TencentWorkbuddy_T1.yaml"),
                        help="黑盒运行记录 YAML（L0/L1 模式，默认评测此文件）")
    parser.add_argument("--out", default=str(ROOT / "out"))
    # 可替换后端（P0：M2/M3 全量实跑）
    parser.add_argument("--preset", default=None, choices=sorted(PRESETS),
                        help="云端裁判 preset（api_base/model/密钥环境变量一次性配好）")
    parser.add_argument("--embedding", default="hashing", choices=["hashing", "api"],
                        help="M2 SIS 的 Embedding 后端：hashing（默认，离线确定）或 api")
    parser.add_argument("--embedding-model", default="",
                        help="api 模式的 embedding 模型名（如 bge-m3）")
    parser.add_argument("--judge", default="mock", choices=["mock", "api"],
                        help="M3 TDR 的 Judge 后端：mock（默认，离线确定）或 api")
    parser.add_argument("--model", default="", help="api 模式的 Judge 模型名")
    parser.add_argument("--api-base", default="",
                        help="OpenAI 兼容服务地址，如 http://localhost:11434/v1")
    parser.add_argument("--api-key", default="",
                        help="API Key（不推荐；优先用 preset + 环境变量注入）")
    parser.add_argument("--api-key-env", default="",
                        help="读取 API Key 的环境变量名（覆盖 preset 默认）")
    parser.add_argument("--a2a-log", default=None, help="A2A 抓包 JSON-Lines，计算 LCS 生命周期合规")
    parser.add_argument("--tck-report", default=None, help="a2a-tck compatibility.json，折算 TCK 分")
    parser.add_argument("--agent-card", default=None, help="AgentCard JSON，检查签名（含国密提案）")
    parser.add_argument("--require-guomi", action="store_true", help="要求 AgentCard 含国密签名")
    args = parser.parse_args()

    if args.aggregate:
        _cmd_aggregate(args)
    else:
        _cmd_evaluate(args)


if __name__ == "__main__":
    main()
