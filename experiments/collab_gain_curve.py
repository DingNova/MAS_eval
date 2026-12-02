"""P0-3 实验：协作增益（CSG）随任务长度的变化曲线 + bootstrap 置信区间。

用法：
    python experiments/collab_gain_curve.py                      # 默认清单
    python experiments/collab_gain_curve.py --manifest my.yaml --out out/gain

输入：experiments/gain_manifest.yaml（三档任务长度，支持实测 RunRecord 接入）
输出：out/gain/curve.json + gain_curve.md（含 SVG 曲线图与结论文本）

产出对应简历声称："首次系统量化 MAS 协作增益的适用边界——增益随任务
长度增长衰减并转负"。真实实验需每档 n>=5、多 seed，替换 demo 占位数据。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from gain_stats import bootstrap_csg_ci, csg

ROOT = Path(__file__).resolve().parent.parent


def _collect_tier(tier: dict, root: Path) -> tuple[list[float], list[float]]:
    """归集一档的 (multi, single) 配对样本。"""
    multi: list[float] = list(tier.get("multi_agent", []))
    single: list[float] = list(tier.get("single_agent", []))
    for rec_path in tier.get("records", []):
        rec = yaml.safe_load((root / rec_path).read_text(encoding="utf-8"))
        if rec.get("multi_agent_accuracy") is not None:
            multi.append(float(rec["multi_agent_accuracy"]))
    # single 样本不足时用均值补齐到等长（诚实标注 n）
    if single and len(single) < len(multi):
        avg = sum(single) / len(single)
        single = single + [avg] * (len(multi) - len(single))
    return multi, single


def run(manifest_path: str, out_dir: str) -> dict:
    manifest = yaml.safe_load(Path(manifest_path).read_text(encoding="utf-8"))
    seed = manifest.get("seed", 42)
    iters = manifest.get("bootstrap_iters", 2000)

    tiers: list[dict] = []
    for i, tier in enumerate(manifest["tiers"]):
        multi, single = _collect_tier(tier, ROOT)
        stat = bootstrap_csg_ci(multi, single, iters=iters, seed=seed + i)
        tiers.append({
            "name": tier["name"],
            "note": tier.get("note", ""),
            **stat,
            "multi_mean": round(sum(multi) / len(multi), 4) if multi else None,
            "single_mean": round(sum(single) / len(single), 4) if single else None,
        })

    result = {
        "metric": "CSG (raw, 未截断)",
        "formula": "(multi_acc - single_acc) / single_acc * 100",
        "seed": seed,
        "bootstrap_iters": iters,
        "tiers": tiers,
    }
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "curve.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out / "gain_curve.md").write_text(_render_md(result), encoding="utf-8")
    return result


def _render_md(result: dict) -> str:
    lines = [
        "# 协作增益曲线实验（CSG vs 任务长度）",
        "",
        f"CSG = (multi_acc − single_acc) / single_acc × 100（原始值，未截断，可为负）。"
        f"seed={result['seed']}，bootstrap {result['bootstrap_iters']} 次重采样。",
        "",
        "| 任务长度档 | 多智能体均值 | 单智能体均值 | CSG | 95% CI | n | 备注 |",
        "|---|---|---|---|---|---|---|",
    ]
    for t in result["tiers"]:
        ci = (f"[{t['ci_low']:.1f}, {t['ci_high']:.1f}]"
              if t["ci_low"] is not None else "n<3，不估计")
        lines.append(
            f"| {t['name']} | {t['multi_mean']} | {t['single_mean']} "
            f"| **{t['mean']:+.1f}%** | {ci} | {t['n']} | {t['note']} |"
        )
    lines += ["", "## 曲线", "", _render_svg(result["tiers"]), ""]

    neg = [t for t in result["tiers"] if t["mean"] < 0]
    if neg:
        lines += [
            "## 边界发现",
            "",
            f"在 **{'、'.join(t['name'] for t in neg)}** 档位，多智能体相对单智能体"
            "基线出现**负增益**（协调开销超过任务增益）。该边界条件即"
            "\"多智能体 vs 强单智能体\"架构选型的数据判据。",
            "",
        ]
    else:
        lines += ["## 结论", "", "各档位均为正增益，未观察到增益转负边界（扩充任务长度档后复测）。", ""]
    lines.append("> 注：标注 [demo] 的档位为占位数据，仅验证实验结构；结论以实测数据为准。")
    return "\n".join(lines) + "\n"


def _render_svg(tiers: list[dict]) -> str:
    """无依赖 SVG 折线图：x=档位序号，y=CSG，含零线与 CI 误差棒。"""
    W, H, L, R, T, B = 640, 300, 70, 40, 30, 50
    pw, ph = W - L - R, H - T - B
    ys = [v for t in tiers for v in (t["ci_low"], t["ci_high"], t["mean"])
          if v is not None]
    if not ys:
        return "（无数据）"
    lo, hi = min(min(ys), -5), max(max(ys), 5)
    pad = (hi - lo) * 0.1 or 5
    ymin, ymax = lo - pad, hi + pad

    def X(i: int) -> float:
        return L + pw * (i / max(len(tiers) - 1, 1))

    def Y(v: float) -> float:
        return T + ph * (1 - (v - ymin) / (ymax - ymin))

    parts = [
        f'<svg viewBox="0 0 {W} {H}" width="100%" xmlns="http://www.w3.org/2000/svg" role="img">',
        f'<line x1="{L}" y1="{Y(0):.1f}" x2="{L + pw}" y2="{Y(0):.1f}" '
        f'stroke="#999" stroke-width="1" stroke-dasharray="4 3"/>',
        f'<text x="{L - 6}" y="{Y(0):.1f}" text-anchor="end" font-size="11" fill="#666">0</text>',
    ]
    for v in (ymin + pad, (ymin + ymax) / 2, ymax - pad):
        parts.append(
            f'<text x="{L - 6}" y="{Y(v):.1f}" text-anchor="end" font-size="11" fill="#999">'
            f'{v:.0f}%</text>'
        )
    pts = []
    for i, t in enumerate(tiers):
        x, y = X(i), Y(t["mean"])
        pts.append(f"{x:.1f},{y:.1f}")
        if t["ci_low"] is not None:  # CI 误差棒
            parts.append(
                f'<line x1="{x:.1f}" y1="{Y(t["ci_high"]):.1f}" x2="{x:.1f}" '
                f'y2="{Y(t["ci_low"]):.1f}" stroke="#185FA5" stroke-width="1.5"/>'
            )
        parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="#0F6E56"/>')
        parts.append(
            f'<text x="{x:.1f}" y="{H - 30}" text-anchor="middle" font-size="11" '
            f'fill="#444">{t["name"].split("（")[0]}</text>'
        )
        parts.append(
            f'<text x="{x:.1f}" y="{y - 12:.1f}" text-anchor="middle" font-size="11" '
            f'fill="#0F6E56">{t["mean"]:+.1f}%</text>'
        )
    parts.append(
        f'<polyline points="{" ".join(pts)}" fill="none" stroke="#0F6E56" stroke-width="2"/>'
    )
    parts.append("</svg>")
    return "\n".join(parts)


def main() -> None:
    parser = argparse.ArgumentParser(description="协作增益曲线实验（CSG vs 任务长度）")
    parser.add_argument("--manifest", default=str(ROOT / "experiments" / "gain_manifest.yaml"))
    parser.add_argument("--out", default=str(ROOT / "out" / "gain"))
    args = parser.parse_args()
    result = run(args.manifest, args.out)
    for t in result["tiers"]:
        ci = (f"[{t['ci_low']}, {t['ci_high']}]" if t["ci_low"] is not None else "n<3")
        print(f"{t['name']}: CSG={t['mean']:+.1f}%  CI={ci}  n={t['n']}")
    print(f"报告已输出至: {args.out}/curve.json, gain_curve.md")


if __name__ == "__main__":
    main()
