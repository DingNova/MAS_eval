"""取数进度跟踪：读取 collection_manifest.yaml，核对采集状态与实际文件。

用法：
    python scripts/collection_status.py                    # 状态表 + 完成度
    python scripts/collection_status.py --product dify-local
    python scripts/collection_status.py --todo             # 只列 pending 项
    python scripts/collection_status.py --advance          # 状态自动推进并写回

--advance 推进规则（与 evidence_qc.py 配合组成 pending -> qc_ok 全链）：
    pending   + record 文件已存在                -> collected
    collected + out/<product>/<task>_run<k>/report.json 已产出 -> evaluated
    evaluated / qc_ok / qc_failed                         -> 不动（QC 交给 evidence_qc.py --update）
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "records" / "collection_manifest.yaml"

STATUS_ORDER = ["pending", "collected", "evaluated", "qc_ok", "qc_failed"]

# 空白模板占位内容（gen_runrecord_templates.py 生成的骨架）——不算已采集
_RECORD_PLACEHOLDERS = ("（粘贴产品原始输出）", "")
_UNFILLED_MARKS = ("（", "null")


def _record_filled(path: Path) -> bool:
    """record 是否已实际填写（RunRecord YAML 需 final_output 非占位；trace JSON 需可解析）。"""
    if not path.exists() or path.stat().st_size == 0:
        return False
    try:
        if path.suffix in (".yaml", ".yml"):
            import yaml
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            fo = str(data.get("final_output", "")).strip()
            if fo in _RECORD_PLACEHOLDERS:
                return False
            return True
        # trace.json / 其他 JSON
        import json
        json.loads(path.read_text(encoding="utf-8"))
        return True
    except Exception:
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="取数矩阵进度跟踪")
    parser.add_argument("--manifest", default=str(MANIFEST))
    parser.add_argument("--product", default=None, help="只看指定产品")
    parser.add_argument("--todo", action="store_true", help="只列 pending 项")
    parser.add_argument("--advance", action="store_true",
                        help="状态自动推进（pending->collected->evaluated）并写回 manifest")
    args = parser.parse_args()

    try:
        import yaml
    except ImportError:
        print("需要 pyyaml：请使用托管 venv 或 pip install pyyaml")
        return 2

    mpath = Path(args.manifest)
    manifest = yaml.safe_load(mpath.read_text(encoding="utf-8"))
    counts: dict[str, int] = {s: 0 for s in STATUS_ORDER}
    rows: list[tuple[str, str, int, str, str, str, str]] = []
    advanced: list[str] = []

    for product in manifest.get("products", []):
        pname = product["name"]
        if args.product and pname != args.product:
            continue
        for run in product.get("runs", []):
            status = run.get("status", "pending")
            record = ROOT / run.get("record", "___missing___")
            evidence = ROOT / run.get("evidence", "___missing___")
            report_json = ROOT / "out" / pname / f"{run['task']}_run{run['run']}" / "report.json"

            # ---- --advance：状态自动推进 ----
            if args.advance:
                if status == "pending" and _record_filled(record):
                    run["status"] = status = "collected"
                    advanced.append(f"{pname}/{run['task']}_run{run['run']}: pending -> collected")
                elif status == "collected" and report_json.exists():
                    run["status"] = status = "evaluated"
                    advanced.append(f"{pname}/{run['task']}_run{run['run']}: collected -> evaluated")

            counts[status] = counts.get(status, 0) + 1
            # 实际文件核对（以 status 为准，文件缺失给出警告）
            record_ok = record.exists()
            ev_ok = evidence.exists() and any(evidence.iterdir()) if evidence.exists() else False
            warn = []
            if status in ("collected", "evaluated", "qc_ok") and not record_ok:
                warn.append("record 缺失")
            if status in ("collected", "evaluated", "qc_ok") and not ev_ok:
                warn.append("存证缺失")
            if status == "pending" and _record_filled(record):
                warn.append("record 已填写但状态仍为 pending")
            if status == "evaluated" and not report_json.exists() and not args.advance:
                warn.append("evaluated 但 report.json 缺失")
            rows.append((pname, run["task"], run["run"], status,
                         "✓" if record_ok else "✗", "✓" if ev_ok else "✗",
                         "; ".join(warn) or run.get("notes", "")))

    if args.todo:
        rows = [r for r in rows if r[3] == "pending"]

    # 输出
    total = len(rows)
    print(f"取数矩阵进度 — manifest: {args.manifest}")
    print(f"总 run 数: {total}   " +
          "  ".join(f"{s}: {counts.get(s, 0)}" for s in STATUS_ORDER if counts.get(s)))
    done = counts.get("qc_ok", 0)
    if total:
        print(f"完成度（qc_ok）: {done}/{total} = {done / total:.0%}")
    print()
    print(f"{'产品':<16} {'任务':<6} {'run':<4} {'状态':<10} {'记录':<4} {'存证':<4} 备注")
    print("-" * 80)
    for pname, task, run, status, rec, ev, note in rows:
        print(f"{pname:<16} {task:<6} {run:<4} {status:<10} {rec:<4} {ev:<4} {note}")

    if any("record 缺失" in r[6] or "存证缺失" in r[6] for r in rows):
        print("\n⚠️ 存在不一致项（状态标记已完成但文件/存证缺失），请核对。")

    if args.advance:
        if advanced:
            print(f"\n已推进 {len(advanced)} 条状态：")
            for line in advanced:
                print(f"  {line}")
            mpath.write_text(yaml.safe_dump(manifest, allow_unicode=True,
                                            sort_keys=False), encoding="utf-8")
            print(f"manifest 已写回: {mpath}")
        else:
            print("\n无可推进项（pending 需 record 存在；collected 需 report.json 已产出）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
