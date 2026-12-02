"""快速运行评测脚本：直接执行默认评测（Tencent WorkBuddy T1）。"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from mas_eval.harness import load_run_record
from mas_eval.ingest import load_tasks
from mas_eval.pipeline import evaluate_record

ROOT = Path(__file__).parent


async def main():
    record = load_run_record(ROOT / "examples" / "TencentWorkbuddy_T1.yaml")
    tasks = await load_tasks(ROOT / "examples" / "tasks.yaml")
    result = await evaluate_record(record, tasks, out_dir=ROOT / "out")

    print(f"产品: {result.get('product', '-')}")
    print(f"可观测性: {result.get('observability', '-')}")
    print(f"任务: {result['task_id']}")
    print("\n指标得分:")
    for code, value in result["scores"].items():
        print(f"  {code}: {value:.2f}")
    if result.get("not_evaluated"):
        print(f"\n未评测: {', '.join(result['not_evaluated'])}")
    print("\n层级汇总:")
    for layer, value in result["layer_summary"].items():
        text = f"{value:.2f}" if value is not None else "未评测"
        print(f"  [{layer}] {text}")
    print(f"\n报告已输出至: out/report.json, out/report.md")


if __name__ == "__main__":
    asyncio.run(main())
