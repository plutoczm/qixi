"""EV3 离线评测执行与报告 CLI（S12.55–S12.57）。

全程离线：只读取版本化数据集（严格校验后）→ 隔离执行 → 指标/错误分析 →
可复现报告。真实供应商/模型调用为 0；真实 LLM 推理未授权时按 ``not_run`` 报告。

用法示例：
    # 需求理解：规则解析基线（dev / test）
    python -X utf8 scripts/evaluation/run_offline_eval.py --kind requirement --split dev --mode rule
    # 需求理解：假模型（启发式）基线
    python -X utf8 scripts/evaluation/run_offline_eval.py --kind requirement --split test --mode fake
    # 历史观察回放（N/A 排序）
    python -X utf8 scripts/evaluation/run_offline_eval.py --kind replay
    # 合成工作流可靠性
    python -X utf8 scripts/evaluation/run_offline_eval.py --kind workflow
    # 同条件版本对比（两次不同 interpreter/策略的报告）
    python -X utf8 scripts/evaluation/run_offline_eval.py --compare A.json B.json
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
from stay_agent.devmode import eval_execution as ex  # noqa: E402
from stay_agent.devmode import eval_metrics as em  # noqa: E402
from stay_agent.devmode import eval_report as er  # noqa: E402
from stay_agent.devmode import policy as dev_policy  # noqa: E402

REPORTS = ROOT / "runtime" / "evaluation" / "reports"
PUBLIC = ROOT / "datasets" / "evaluation"
REAL = ROOT / "runtime" / "evaluation"

_MODES = {"requirement": ("rule", "fake", "real"), "replay": ("replay",), "workflow": ("workflow",)}


def _default_dataset(kind: str, split: str | None) -> Path:
    if kind == "requirement":
        return PUBLIC / f"requirement.{split}.jsonl"
    if kind == "workflow":
        return PUBLIC / "workflow.jsonl"
    return REAL / "replay" / "cleaned-replay.jsonl"


def _allowed_root(kind: str) -> Path:
    return PUBLIC if kind in ("requirement", "workflow") else REAL


def _build_interpreter(kind: str, mode: str, reference_date: str, predictions: dict | None,
                       *, authorize_real: bool = False, max_calls: int = 0,
                       model: str = "deepseek-flash"):
    today = __import__("datetime").date.fromisoformat(reference_date)
    if kind != "requirement":
        return None
    if mode == "rule":
        return ex.RuleInterpreter(today=today)
    if mode == "fake":
        if predictions:
            return ex.ScriptedInterpreter(predictions)
        return ex.HeuristicInterpreter()
    if mode == "real":
        from stay_agent.devmode.eval_real_model import RealModelInterpreter, RealModelNotAuthorized

        if not authorize_real or max_calls <= 0:
            raise SystemExit("real mode requires --authorize-real and an explicit positive --max-calls")
        try:
            return RealModelInterpreter(max_calls=max_calls, model=model)
        except RealModelNotAuthorized as error:
            raise SystemExit(str(error))
    raise SystemExit(f"mode {mode!r} not valid for requirement")


def _limitations(kind: str, mode: str) -> list[str]:
    if kind == "requirement":
        base = [
            "需求理解参考为模板自动生成（review_status=provisional），非人工金标；指标为离线基线，不是真实 LLM 准确率。",
            "禁止使用 test 集调参；本次为固定评测而非调优。",
        ]
        if mode == "real":
            base.append("真实 LLM 推理未授权，本轮 not_run。")
        return base
    if kind == "replay":
        return [
            "历史观察无 score/reviews，排序 P@5/NDCG 为 N/A；无独立实体标注，身份匹配准确率 N/A。",
            "逐来源 source_status 为空表示采集未记录，非“成功”，不编造。",
        ]
    return ["合成工作流在进程内模拟，真实调用 0，不代表供应商容量或真实延迟。"]


def _run(args) -> int:
    kind = args.kind
    split = args.split
    if kind == "requirement" and split is None:
        split = "dev"
    mode = args.mode or ("rule" if kind == "requirement" else kind)
    if mode not in _MODES[kind]:
        raise SystemExit(f"mode {mode!r} invalid for {kind}; choose {_MODES[kind]}")

    dataset_path = Path(args.dataset) if args.dataset else _default_dataset(kind, split)
    records = ed.load_dataset(kind, dataset_path, allowed_root=_allowed_root(kind))
    if getattr(args, "limit", 0) and args.limit > 0:
        records = records[: args.limit]
    summary = ed.summarize(kind, records)

    predictions = None
    if args.predictions:
        predictions = json.loads(Path(args.predictions).read_text(encoding="utf-8"))
    interpreter = _build_interpreter(
        kind, mode, args.reference_date, predictions,
        authorize_real=getattr(args, "authorize_real", False),
        max_calls=getattr(args, "max_calls", 0),
        model=getattr(args, "model", "deepseek-flash"),
    )

    policy = None
    if args.policy:
        policy = dev_policy.merge_policy(json.loads(Path(args.policy).read_text(encoding="utf-8")))

    run = ex.run(kind, records, interpreter=interpreter, policy=policy)
    metrics = em.compute_metrics(run)
    errors = em.error_analysis(run)

    interpreter_id = getattr(interpreter, "id", mode) if interpreter is not None else mode
    config = er.RunConfig(
        dataset_kind=kind,
        dataset_version=(records[0]["dataset_version"] if records else "unknown"),
        split=split,
        mode=mode,
        interpreter_id=interpreter_id,
        reference_date=args.reference_date,
        policy_digest=er.policy_digest(policy),
        sample_order=tuple(r["case_id"] for r in records),
    )
    limitations = _limitations(kind, mode)
    if mode == "real" and interpreter is not None:
        limitations = [
            f"真实 LLM（{getattr(interpreter, 'model', 'unknown')}）授权运行 {run.real_calls} 次；"
            "小样本单轮，非总体准确率；参考标注仍为 provisional，人工复核未完成。",
            "禁止使用 test 集调参；本次为固定评测而非调优。",
        ]
    report = er.build_report(config=config, run=run, metrics=metrics, errors=errors,
                             dataset_summary=summary, limitations=limitations)

    out = Path(args.out) if args.out else REPORTS / f"{kind}-{split or 'all'}-{mode}.json"
    er.save_report(report, out)
    print(json.dumps({
        "kind": kind, "split": split, "mode": mode, "records": len(records),
        "real_calls": run.real_calls, "fake_calls": run.fake_calls,
        "report": str(out),
        "metrics_head": {k: v for k, v in metrics.items()
                         if k in ("micro_f1", "field_exact_match_rate", "full_condition_match_rate",
                                  "recall_coverage", "ranking_scoreable_rows", "terminal_match_rate",
                                  "invariant_pass_rate", "real_calls", "fake_calls")},
        "n_errors": len(errors),
    }, ensure_ascii=False, indent=2))
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="EV3 offline evaluation runner (no network).")
    parser.add_argument("--kind", choices=["requirement", "replay", "workflow"])
    parser.add_argument("--split", choices=["dev", "test", "all"], default=None)
    parser.add_argument("--mode", default=None)
    parser.add_argument("--dataset", default=None)
    parser.add_argument("--predictions", default=None, help="JSON map case_id->prediction (fake/scripted)")
    parser.add_argument("--policy", default=None, help="JSON policy override (workflow)")
    parser.add_argument("--reference-date", default="2026-12-10")
    parser.add_argument("--out", default=None)
    parser.add_argument("--limit", type=int, default=0, help="only take the first N records (bounded real run)")
    parser.add_argument("--authorize-real", action="store_true", help="confirm real-LLM inference is authorized")
    parser.add_argument("--max-calls", type=int, default=0, help="hard cap on real model calls")
    parser.add_argument("--model", default="deepseek-flash")
    parser.add_argument("--compare", nargs=2, metavar=("A", "B"), default=None)
    args = parser.parse_args(argv)

    if args.compare:
        try:
            result = er.compare_reports(er.load_report(args.compare[0]), er.load_report(args.compare[1]))
        except er.IncomparableError as error:
            print(json.dumps({"comparable": False, "reason": error.reason}, ensure_ascii=False, indent=2))
            return 2
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if not args.kind:
        parser.error("--kind is required unless --compare is used")
    return _run(args)


if __name__ == "__main__":
    raise SystemExit(main())
