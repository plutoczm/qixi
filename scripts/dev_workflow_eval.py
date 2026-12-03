"""Run the offline workflow evaluation (S12.28).

Examples:
    python scripts/dev_workflow_eval.py
    python scripts/dev_workflow_eval.py --dataset path/to/captured.jsonl
    python scripts/dev_workflow_eval.py --out runtime/eval_report.json

Offline only: reuses the offline rule parser and pure ranking engine. It never
contacts a supplier, model or live database. A captured JSONL dataset is scored
without any network access; live supplier evaluation requires separate
approval and a quota-bound run.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from stay_agent.devmode import evaluation  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Offline workflow evaluation")
    parser.add_argument("--dataset", help="captured JSONL dataset path")
    parser.add_argument("--out", help="write the JSON report to this path")
    args = parser.parse_args()

    if args.dataset:
        report = evaluation.evaluate_file(Path(args.dataset))
    else:
        report = evaluation.evaluate()

    text = json.dumps(report, ensure_ascii=False, indent=2)
    print(text)
    if args.out:
        target = Path(args.out)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
