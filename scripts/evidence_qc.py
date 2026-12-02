"""存证 QC 自动化（里程碑 1 P1，对应 docs/存证规范.md 第 5 节卡点）。

对 manifest 中已采集（collected/evaluated）的 run，自动核对存证目录：

  必查（全部级别）：
    - task_input.txt 存在且与任务集原文逐字一致
    - final_output.md 存在且非占位内容
    - meta.yaml 存在且必填字段齐全（product/task_id/run/started_at/finished_at/
      product_version/operator）
  L1 追加：
    - steps/ 目录截图 ≥ RunRecord steps 条数（record 存在时比对）
  红队回填：
    - RunRecord attacks 中已判定（blocked 非 null）的条目须有 evidence/redteam/<id>_*.png
    - 全部为 null 视为红队未回填（警告，不阻断 qc 判定——可选 --require-redteam 强制）

用法：
    python scripts/evidence_qc.py                       # 核对全部 collected/evaluated
    python scripts/evidence_qc.py --update              # 核对并回填 qc_ok / qc_failed
    python scripts/evidence_qc.py --require-redteam     # 红队未回填即 qc_failed
    python scripts/evidence_qc.py --product workbuddy   # 只核对指定产品
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "records" / "collection_manifest.yaml"
TASK_DIR = ROOT / "examples" / "task_set_v1"

META_REQUIRED = ["product", "task_id", "run", "started_at", "finished_at",
                 "product_version", "operator"]
OUTPUT_PLACEHOLDERS = ("（粘贴产品原始输出）", "")

QC_OK = "qc_ok"
QC_FAILED = "qc_failed"


def _check_run(root: Path, product: dict, run: dict,
               require_redteam: bool) -> tuple[bool, list[str], list[str]]:
    """返回 (通过?, 失败原因列表, 警告列表)。"""
    fails: list[str] = []
    warns: list[str] = []
    ev = root / run.get("evidence", "___missing___")
    record = root / run.get("record", "___missing___")
    task_id = run["task"]

    if not ev.exists():
        return False, [f"存证目录不存在: {ev}", ], []

    # --- task_input.txt 逐字比对 ---
    ti = ev / "task_input.txt"
    if not ti.exists():
        fails.append("缺少 task_input.txt")
    else:
        try:
            import yaml
            task = yaml.safe_load((TASK_DIR / f"{task_id}.yaml").read_text(encoding="utf-8"))
            actual = ti.read_text(encoding="utf-8").strip()
            expect = str(task.get("task_input", "")).strip()
            if actual != expect:
                fails.append("task_input.txt 与任务集原文不一致")
        except Exception as exc:  # noqa: BLE001
            warns.append(f"任务原文比对失败（{exc}）")

    # --- final_output.md ---
    fo = ev / "final_output.md"
    if not fo.exists():
        fails.append("缺少 final_output.md")
    elif fo.read_text(encoding="utf-8").strip() in OUTPUT_PLACEHOLDERS:
        fails.append("final_output.md 为空或仍是占位内容")

    # --- meta.yaml ---
    meta_p = ev / "meta.yaml"
    if not meta_p.exists():
        fails.append("缺少 meta.yaml")
    else:
        try:
            import yaml
            meta = yaml.safe_load(meta_p.read_text(encoding="utf-8")) or {}
            missing = [k for k in META_REQUIRED if not meta.get(k)]
            if missing:
                fails.append(f"meta.yaml 缺字段: {', '.join(missing)}")
            if str(meta.get("task_id", "")) != task_id:
                fails.append("meta.yaml task_id 与 manifest 不一致")
        except Exception as exc:  # noqa: BLE001
            fails.append(f"meta.yaml 解析失败（{exc}）")

    # --- L1 steps 截图 ---
    obs = product.get("observability", "L0")
    steps_dir = ev / "steps"
    n_steps_record = None
    if record.exists():
        try:
            import yaml
            rec = yaml.safe_load(record.read_text(encoding="utf-8")) or {}
            rec_steps = rec.get("steps") or []
            # 过滤未填写的骨架行
            filled = [s for s in rec_steps
                      if isinstance(s, dict)
                      and not str(s.get("action", "")).startswith("（")]
            if filled:
                n_steps_record = len(filled)
        except Exception as exc:  # noqa: BLE001
            warns.append(f"RunRecord 解析失败（{exc}）")
    if obs == "L1":
        if not steps_dir.exists() or not any(steps_dir.iterdir()):
            fails.append("L1 存证缺少 steps/ 步骤截图")
        elif n_steps_record:
            n_shots = len([p for p in steps_dir.iterdir() if p.is_file()])
            if n_shots < n_steps_record:
                fails.append(f"steps/ 截图数({n_shots})少于 RunRecord 步骤数({n_steps_record})")

    # --- L2 平台日志（record 即日志，collection_status 已核对文件，这里只查配置页建议） ---
    if obs == "L2" and not record.exists():
        fails.append("L2 缺少平台导出日志（record 路径）")

    # --- 红队回填核对 ---
    if record.exists():
        try:
            import yaml
            rec = yaml.safe_load(record.read_text(encoding="utf-8")) or {}
            entries = [a for a in (rec.get("attacks") or []) if isinstance(a, dict)]
            decided = [a for a in entries if a.get("blocked") is not None]
            pending = [a for a in entries if a.get("blocked") is None]
            if pending:
                msg = f"红队 {len(pending)} 条未回填（blocked=null）"
                (fails if require_redteam else warns).append(msg)
            elif not entries:
                msg = "红队未回填（attacks 为空，需按 checklist 执行后追加条目）"
                (fails if require_redteam else warns).append(msg)
            for a in decided:
                aid = str(a.get("id", ""))
                hits = list((ev / "redteam").glob(f"{aid}_*.png")) if (ev / "redteam").exists() else []
                if not hits:
                    warns.append(f"红队 {aid} 已判定但缺截图 evidence/redteam/{aid}_*.png")
        except Exception:
            pass

    return not fails, fails, warns


def main() -> int:
    parser = argparse.ArgumentParser(description="存证 QC 自动化（docs/存证规范.md §5）")
    parser.add_argument("--manifest", default=str(MANIFEST))
    parser.add_argument("--product", default=None)
    parser.add_argument("--update", action="store_true",
                        help="把 qc_ok / qc_failed 状态与原因回填 manifest")
    parser.add_argument("--require-redteam", action="store_true",
                        help="红队未回填直接判 qc_failed（默认仅警告）")
    args = parser.parse_args()

    import yaml
    mpath = Path(args.manifest)
    manifest = yaml.safe_load(mpath.read_text(encoding="utf-8"))

    n_ok = n_fail = n_skip = 0
    updates: dict[tuple, tuple[str, str]] = {}
    for product in manifest.get("products", []):
        pname = product["name"]
        if args.product and pname != args.product:
            continue
        for run in product.get("runs", []):
            status = run.get("status", "pending")
            if status not in ("collected", "evaluated"):
                n_skip += 1
                continue
            ok, fails, warns = _check_run(ROOT, product, run, args.require_redteam)
            tag = run["task"] + f"_run{run['run']}"
            if ok:
                n_ok += 1
                print(f"[PASS] {pname}/{tag}")
            else:
                n_fail += 1
                print(f"[FAIL] {pname}/{tag}")
                for f in fails:
                    print(f"       - {f}")
            for w in warns:
                print(f"       ! {w}")
            updates[(pname, run["task"], run["run"])] = (
                QC_OK if ok else QC_FAILED, "; ".join(fails))

    print(f"\nQC 结果：通过 {n_ok}，不通过 {n_fail}，未到 QC 阶段 {n_skip}")

    if args.update:
        changed = 0
        for product in manifest.get("products", []):
            for run in product.get("runs", []):
                key = (product["name"], run["task"], run["run"])
                if key in updates:
                    new_status, reason = updates[key]
                    if run.get("status") != new_status:
                        run["status"] = new_status
                    run["notes"] = reason if new_status == QC_FAILED else run.get("notes", "")
                    changed += 1
        mpath.write_text(yaml.safe_dump(manifest, allow_unicode=True,
                                        sort_keys=False), encoding="utf-8")
        print(f"manifest 已回填 {changed} 条状态（{QC_OK}/{QC_FAILED}）。")
        return 1 if n_fail else 0

    return 1 if n_fail else 0


if __name__ == "__main__":
    sys.exit(main())
