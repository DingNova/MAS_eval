"""P0-2 实验：LLM Judge 与专家标注的一致性校准（Cohen's Kappa）。

用法：
    # 离线冒烟（默认 Mock Judge，无需网络）
    python experiments/anchor_kappa.py
    # 真实裁判（OpenAI 兼容服务，显式参数）
    python experiments/anchor_kappa.py --judge api --api-base http://localhost:11434/v1 \
        --model qwen2.5:14b
    # 真实裁判（云端 preset，key 在本地终端注入环境变量，不落盘）
    PowerShell: $env:DEEPSEEK_API_KEY="sk-xxxxxxxx"
    python experiments/anchor_kappa.py --judge api --preset deepseek

输入：experiments/anchor_set.yaml（人工锚定标注，52 条五档）
输出：out/kappa/kappa.json + kappa.md（含分歧样本明细）

产出对应简历声称："多裁判与专家标注一致性 κ=xxx"——真实实验需将
anchor_set.yaml 扩充到 50+ 条并回填专家标注后，用 --judge api 运行。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from mas_eval.clients import build_judge
from mas_eval.clients.presets import PRESETS, resolve_credentials
from kappa_stats import BAND_NAMES, bin_score, cohen_kappa, mae, quadratic_weighted_kappa

ROOT = Path(__file__).resolve().parent.parent


def run(judge_backend: str, anchor_path: str, api_base: str, api_key: str,
        model: str, out_dir: str) -> dict:
    judge = build_judge(judge_backend, model, api_base, api_key)
    data = yaml.safe_load(Path(anchor_path).read_text(encoding="utf-8"))
    samples = data["samples"]

    async def _collect() -> list[dict]:
        rows = []
        for s in samples:
            judge_score = await judge.score(s["prompt"])
            rows.append({
                "id": s["id"],
                "human": float(s["human_score"]),
                "judge": round(judge_score, 2),
            })
        return rows

    rows = asyncio.run(_collect())
    human_bins = [bin_score(r["human"]) for r in rows]
    judge_bins = [bin_score(r["judge"]) for r in rows]

    result = {
        "judge_backend": judge_backend,
        "model": model or judge_backend,
        "num_samples": len(rows),
        "percent_agreement": round(
            sum(1 for h, j in zip(human_bins, judge_bins) if h == j) / len(rows) * 100, 2
        ),
        "cohen_kappa": round(cohen_kappa(human_bins, judge_bins), 4),
        "quadratic_weighted_kappa": round(
            quadratic_weighted_kappa(human_bins, judge_bins), 4
        ),
        "mae": round(mae([r["human"] for r in rows], [r["judge"] for r in rows]), 2),
        "per_sample": rows,
    }

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "kappa.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    _write_md(result, human_bins, judge_bins, out / "kappa.md")
    return result


def _write_md(result: dict, human_bins: list[int], judge_bins: list[int],
              path: Path) -> None:
    lines = [
        "# Judge 锚定校准报告（κ 实验）",
        "",
        f"- 裁判后端: `{result['judge_backend']}`（model={result['model']}）",
        f"- 样本数: {result['num_samples']}",
        f"- 原始一致率: **{result['percent_agreement']}%**",
        f"- Cohen's κ（五档分箱）: **{result['cohen_kappa']}**",
        f"- 二次加权 κ（QWK）: **{result['quadratic_weighted_kappa']}**",
        f"- 平均绝对误差 MAE: {result['mae']}",
        "",
        "> 解读：κ<0.4 弱 / 0.4-0.6 中等 / 0.6-0.8 可观 / >0.8 接近完全一致；",
        "> QWK 对档次邻近误差更宽容，是评级一致性的主指标。",
        "",
        "## 分档混淆矩阵（行=人工，列=裁判）",
        "",
        "| 人工\\裁判 | " + " | ".join(BAND_NAMES) + " |",
        "|" + "---|" * (len(BAND_NAMES) + 1),
    ]
    k = len(BAND_NAMES)
    for i in range(k):
        counts = [sum(1 for h, j in zip(human_bins, judge_bins)
                      if h == i and j == jv) for jv in range(k)]
        lines.append(f"| {BAND_NAMES[i]} | " + " | ".join(str(c) for c in counts) + " |")

    lines += ["", "## 分歧明细（|人工-裁判| > 20 分）", ""]
    bad = [r for r in result["per_sample"] if abs(r["human"] - r["judge"]) > 20]
    if not bad:
        lines.append("（无重大分歧样本）")
    else:
        lines += ["| 样本 | 人工 | 裁判 | 偏差 |", "|---|---|---|---|"]
        lines += [
            f"| {r['id']} | {r['human']} | {r['judge']} | {r['judge'] - r['human']:+.1f} |"
            for r in bad
        ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Judge 锚定校准实验（κ）")
    parser.add_argument("--anchor-set", default=str(ROOT / "experiments" / "anchor_set.yaml"))
    parser.add_argument("--judge", default="mock", choices=["mock", "api"])
    parser.add_argument("--preset", default=None, choices=sorted(PRESETS),
                        help="云端裁判 preset（api_base/model/密钥环境变量一次性配好）")
    parser.add_argument("--model", default="")
    parser.add_argument("--api-base", default="")
    parser.add_argument("--api-key", default="",
                        help="API Key（不推荐；优先用 preset + 环境变量注入）")
    parser.add_argument("--api-key-env", default="",
                        help="读取 API Key 的环境变量名（覆盖 preset 默认）")
    parser.add_argument("--out", default=str(ROOT / "out" / "kappa"))
    args = parser.parse_args()
    api_base, model, api_key = resolve_credentials(
        args.preset, args.api_base, args.model, args.api_key,
        args.api_key_env, args.judge)
    result = run(args.judge, args.anchor_set, api_base, api_key, model, args.out)
    print(f"样本: {result['num_samples']}  一致率: {result['percent_agreement']}%  "
          f"κ: {result['cohen_kappa']}  QWK: {result['quadratic_weighted_kappa']}")
    print(f"报告已输出至: {args.out}/kappa.json, kappa.md")


if __name__ == "__main__":
    main()
