"""Human-review pipeline CLI for the offline evaluation datasets (EV5/D).

    # 1) 生成人工审核队列（只读数据集，输出待裁决清单）
    python -X utf8 scripts/evaluation/review_eval_sets.py build-queue \
        --kind requirement --split dev \
        --out datasets/evaluation/review/queue.dev.jsonl

    # 2) 复核人填写 decisions（JSONL/JSON），应用到数据集生成 gold/审后文件
    python -X utf8 scripts/evaluation/review_eval_sets.py apply \
        --dataset datasets/evaluation/requirement.dev.jsonl \
        --decisions datasets/evaluation/review/decisions.dev.jsonl \
        --out datasets/evaluation/reviewed/requirement.dev.reviewed.jsonl \
        --kind requirement

    # 3) 汇总状态
    python -X utf8 scripts/evaluation/review_eval_sets.py status \
        --dataset datasets/evaluation/reviewed/requirement.dev.reviewed.jsonl
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

from stay_agent.devmode import eval_datasets as ed  # noqa: E402
from stay_agent.devmode import eval_review as rv  # noqa: E402

PUBLIC = ROOT / "datasets" / "evaluation"


def _load_records(path: Path, kind: str) -> list[dict]:
    if path.resolve().is_relative_to(PUBLIC.resolve()):
        return ed.load_dataset(kind, path, allowed_root=PUBLIC)
    return rv.read_records(path)


def _cmd_build_queue(args) -> int:
    src = Path(args.dataset) if args.dataset else PUBLIC / f"{args.kind}.{args.split}.jsonl"
    records = _load_records(src, args.kind)
    queue = rv.build_queue(records, kind=args.kind)
    rv.write_records(args.out, queue)
    print(json.dumps({"status": "queue_built", "records": len(records),
                      "out": str(args.out)}, ensure_ascii=False, indent=2))
    return 0


def _cmd_apply(args) -> int:
    records = _load_records(Path(args.dataset), args.kind)
    decisions = rv.load_decisions(args.decisions)
    reviewed, summary = rv.apply_decisions(records, decisions)
    rv.write_records(args.out, reviewed)
    print(json.dumps({"status": "applied", "out": str(args.out), **summary}, ensure_ascii=False, indent=2))
    return 0


def _cmd_status(args) -> int:
    records = rv.read_records(args.dataset)
    statuses: dict[str, int] = {}
    for record in records:
        status = record.get("review_status", "provisional")
        statuses[status] = statuses.get(status, 0) + 1
    print(json.dumps({"records": len(records), "by_status": statuses,
                      "gold": statuses.get("human_reviewed", 0)}, ensure_ascii=False, indent=2))
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="EV5 human-review pipeline (offline)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    bq = sub.add_parser("build-queue")
    bq.add_argument("--kind", default="requirement")
    bq.add_argument("--split", default="dev")
    bq.add_argument("--dataset", default=None)
    bq.add_argument("--out", required=True)
    bq.set_defaults(func=_cmd_build_queue)

    ap = sub.add_parser("apply")
    ap.add_argument("--kind", default="requirement")
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--decisions", required=True)
    ap.add_argument("--out", required=True)
    ap.set_defaults(func=_cmd_apply)

    st = sub.add_parser("status")
    st.add_argument("--dataset", required=True)
    st.set_defaults(func=_cmd_status)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except rv.ReviewError as error:
        print(json.dumps({"status": "error", "code": error.code, "message": error.message},
                         ensure_ascii=False, indent=2))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
