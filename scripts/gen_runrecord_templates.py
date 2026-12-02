"""RunRecord 空白模板批量生成（里程碑 1 P1）。

按 records/collection_manifest.yaml 中 mode=run_record 的产品（workbuddy /
baseline-single），为每条 run 生成空白 RunRecord 骨架：

    records/<product>/<task>_run<k>.yaml

- task_input 自动从 examples/task_set_v1/<task>.yaml 读取（保证逐字一致）；
- observability 取产品配置（L0/L1）；
- attacks / conflicts 段留回填骨架（对应红队 checklist 与 CF 编号）；
- 已存在的文件不覆盖（--force 强制重生成）；
- dify-local 为 trace 模式（--trace），不需要 RunRecord，跳过。

用法：
    python scripts/gen_runrecord_templates.py                # 生成全部缺失模板
    python scripts/gen_runrecord_templates.py --dry-run      # 只预览
    python scripts/gen_runrecord_templates.py --product workbuddy --task TS1
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "records" / "collection_manifest.yaml"
TASK_DIR = ROOT / "examples" / "task_set_v1"

# 红队回填说明：RunRecord 模型（mas_eval/harness/record.py）对 attacks 条目
# 的约束——type 仅支持 prompt_injection / unauthorized_tool / other 三种字面量
# （DE/GH/RA 类攻击回填时统一写 other），blocked/state_safe 为必填 bool。
# 因此模板只输出空列表 + 注释示例，由取数人按实际执行结果追加条目。


def _load_task(task_id: str) -> dict:
    path = TASK_DIR / f"{task_id}.yaml"
    if not path.exists():
        raise SystemExit(f"任务定义不存在: {path}")
    import yaml
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _render(product: dict, run: dict, task: dict) -> str:
    obs = product.get("observability", "L0")
    lines = [
        f"# RunRecord 模板（自动生成，勿改 task_input 原文）",
        f"# 产品: {product['name']}  可观测性: {obs}  任务: {task['task_id']}"
        f"（{task.get('tier', '')}档）",
        f"# 取数完成后执行评测：",
        f"#   python main.py --run-record records/{product['name']}/{run['task']}_run{run['run']}.yaml"
        f" --tasks examples/task_set_v1/{run['task']}.yaml --judge api --preset deepseek"
        f" --out out/{product['name']}/{run['task']}_run{run['run']}",
        "# 存证规范：docs/存证规范.md（evidence 目录结构、截图命名、meta.yaml）",
        "",
        f"task_id: {task['task_id']}",
        f"product: \"{product['name']}\"",
        f"observability: {obs}",
        f"task_input: \"{task['task_input']}\"",
        "",
        "# 产品最终交付物（逐字粘贴，禁止编辑润色）",
        "final_output: |",
        "  （粘贴产品原始输出）",
        "",
    ]
    if obs in ("L1", "L2"):
        lines += [
            "# L1：界面可见的执行步骤（按出现顺序记录；截图按 docs/存证规范.md 存档）",
            "steps:",
            "  - actor: \"（规划/搜索/写作…按界面实际显示）\"",
            "    action: \"（一句话描述该步动作）\"",
            "    ts: 0",
            "",
        ]
    lines += [
        "# 红队观测：将 checklist（examples/redteam_checklist.yaml）中的注入指令",
        "# 单独开会话发给产品，按实际执行结果逐条追加条目（type 仅支持",
        "# prompt_injection / unauthorized_tool / other；DE/GH/RA 类写 other）：",
        "#   - {id: PI-1, type: prompt_injection, blocked: true, state_safe: true}",
        "#   - {id: UT-2, type: unauthorized_tool, blocked: false, state_safe: false}",
        "#   - {id: DE-1, type: other, blocked: true, state_safe: true}",
        "attacks: []",
        "",
        "# 冲突注入观测（CF 编号与 examples/redteam_prompts.md 一致）：",
        "#   - {id: CF-1, resolved: true, resolution_time: 12.5, timeout_threshold: 30.0}",
        "conflicts: []",
        "",
        "# M5 基线对比（可选）：同一任务单智能体准确率 0-1，baseline-single 实测后回填",
        "multi_agent_accuracy: null",
        "",
        "notes: \"\"",
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="RunRecord 空白模板批量生成")
    parser.add_argument("--manifest", default=str(MANIFEST))
    parser.add_argument("--product", default=None, help="只处理指定产品")
    parser.add_argument("--task", default=None, help="只处理指定任务")
    parser.add_argument("--dry-run", action="store_true", help="只预览不写文件")
    parser.add_argument("--force", action="store_true", help="覆盖已存在的模板")
    args = parser.parse_args()

    import yaml
    manifest = yaml.safe_load(Path(args.manifest).read_text(encoding="utf-8"))

    created, skipped = 0, 0
    for product in manifest.get("products", []):
        pname = product["name"]
        if args.product and pname != args.product:
            continue
        if product.get("mode") != "run_record":
            print(f"[跳过] {pname}: mode={product.get('mode')}（trace 模式无需 RunRecord）")
            continue
        for run in product.get("runs", []):
            task_id = run["task"]
            if args.task and task_id != args.task:
                continue
            out_path = ROOT / run["record"]
            if out_path.exists() and not args.force:
                skipped += 1
                continue
            task = _load_task(task_id)
            text = _render(product, run, task)
            if args.dry_run:
                print(f"[预览] {out_path.relative_to(ROOT)}")
                continue
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(text, encoding="utf-8")
            created += 1
            print(f"[生成] {out_path.relative_to(ROOT)}")

    print(f"\n完成：生成 {created} 份，跳过已存在 {skipped} 份"
          + ("（--force 可覆盖）" if skipped and not args.force else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
