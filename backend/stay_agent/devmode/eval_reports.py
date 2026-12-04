"""Read-only access to verified evaluation reports for the developer console (EV4 / S12.58).

The developer workbench must display real, already-produced evaluation reports and
export them (JSON / CSV) *without* touching the network, running a real model, or
reading arbitrary files. This module is the single guarded entry point:

* the reports live under ``<runtime_root>/evaluation/reports`` only;
* a report is addressed by a strict identifier (``[A-Za-z0-9][A-Za-z0-9._-]{0,127}``)
  that never contains path separators or ``..`` — no arbitrary path is reachable;
* every loaded report is structurally validated against the EV3 report schema
  before it is shown, so a corrupted or hand-written file is rejected instead of
  being rendered as trustworthy numbers;
* exports are sanitised copies of the stored report (no provider raw responses,
  no user real inputs — the reports themselves are produced offline).

Nothing here starts a run, calls a supplier/model, or writes a file.
"""

from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path
from typing import Any

from ..runtime_paths import resolve_runtime_root
from . import eval_report

REPORTS_SUBDIR = ("evaluation", "reports")
REPORT_VERSION_PREFIX = "xunqi.eval.report."
_REQUIRED_CONFIG = ("dataset_kind", "dataset_version", "split", "mode", "interpreter_id")
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")

# Summary metric keys surfaced in the list view for each dataset kind.
_HEADLINE_KEYS = {
    "requirement": ("micro_f1", "micro_precision", "micro_recall", "field_exact_match_rate",
                    "json_parse_rate", "schema_compliance_rate"),
    "replay": ("recall_coverage", "ranking_scoreable_rows", "quotes_with_score",
               "quotes_with_reviews", "rows_with_source_status"),
    "workflow": ("terminal_match_rate", "invariant_pass_rate", "idempotency_correctness"),
}


class ReportError(Exception):
    """A guarded report access failure with a stable code and HTTP status."""

    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def reports_root(root: Path) -> Path:
    return resolve_runtime_root(root).joinpath(*REPORTS_SUBDIR)


def _safe_id(report_id: Any) -> str:
    if not isinstance(report_id, str) or not _ID_RE.match(report_id) or ".." in report_id:
        raise ReportError("INVALID_REPORT_ID", "报告编号不合法。", 400)
    return report_id


def report_path(root: Path, report_id: Any) -> Path:
    _safe_id(report_id)
    base = reports_root(root).resolve()
    path = (base / (report_id + ".json")).resolve()
    if path.parent != base:
        raise ReportError("INVALID_REPORT_ID", "报告编号不合法。", 400)
    return path


def validate_report(payload: Any) -> dict:
    """Structural validation shared by the list and detail endpoints."""

    if not isinstance(payload, dict):
        raise ReportError("REPORT_INVALID", "报告不是结构化对象。", 422)
    version = payload.get("report_version")
    if not isinstance(version, str) or not version.startswith(REPORT_VERSION_PREFIX):
        raise ReportError("REPORT_INVALID", "缺少或未知的报告版本。", 422)
    config = payload.get("config")
    if not isinstance(config, dict):
        raise ReportError("REPORT_INVALID", "缺少运行配置。", 422)
    for key in _REQUIRED_CONFIG:
        if key == "split":
            if config.get("split") is not None and not isinstance(config.get("split"), str):
                raise ReportError("REPORT_INVALID", "运行配置字段非法：split。", 422)
            continue
        if not isinstance(config.get(key), str) or not config.get(key):
            raise ReportError("REPORT_INVALID", "运行配置缺少字段：%s。" % key, 422)
    if not isinstance(payload.get("metrics"), dict):
        raise ReportError("REPORT_INVALID", "缺少指标对象。", 422)
    if not isinstance(payload.get("dataset_summary"), dict):
        raise ReportError("REPORT_INVALID", "缺少数据集摘要。", 422)
    samples = payload.get("sample_results")
    if not isinstance(samples, list):
        raise ReportError("REPORT_INVALID", "缺少样本结果列表。", 422)
    for key in ("real_calls", "fake_calls"):
        if key in payload and not isinstance(payload[key], int):
            raise ReportError("REPORT_INVALID", "%s 必须为整数。" % key, 422)
    return payload


def _summary(report_id: str, payload: dict) -> dict:
    config = payload["config"]
    metrics = payload["metrics"]
    samples = payload["sample_results"]
    kind = config["dataset_kind"]
    headline = {}
    for key in _HEADLINE_KEYS.get(kind, ()):
        if key in metrics:
            headline[key] = metrics[key]
    failures = sum(1 for sample in samples if sample.get("status") not in (None, "ok"))
    return {
        "id": report_id,
        "valid": True,
        "report_version": payload.get("report_version"),
        "kind": kind,
        "dataset_version": config.get("dataset_version"),
        "split": config.get("split"),
        "mode": config.get("mode"),
        "interpreter_id": config.get("interpreter_id"),
        "reference_date": config.get("reference_date"),
        "generated_at": payload.get("generated_at"),
        "n_samples": len(samples),
        "n_failures": failures,
        "real_calls": payload.get("real_calls", 0),
        "fake_calls": payload.get("fake_calls", 0),
        "headline": headline,
        "n_a": metrics.get("n_a", {}),
    }


def list_reports(root: Path) -> dict:
    base = reports_root(root)
    items: list[dict] = []
    if base.is_dir():
        for path in sorted(base.glob("*.json")):
            report_id = path.stem
            if not _ID_RE.match(report_id):
                continue
            try:
                with path.open(encoding="utf-8") as handle:
                    payload = validate_report(json.load(handle))
                items.append(_summary(report_id, payload))
            except (ReportError, json.JSONDecodeError, OSError) as error:
                code = getattr(error, "code", "REPORT_INVALID")
                items.append({"id": report_id, "valid": False, "reason": code})
    return {
        "reports": items,
        "count": len(items),
        "root": "/".join(REPORTS_SUBDIR),
        "real_calls_allowed": False,
    }


def load_report(root: Path, report_id: Any) -> dict:
    path = report_path(root, report_id)
    if not path.is_file():
        raise ReportError("REPORT_NOT_FOUND", "未找到该评测报告。", 404)
    try:
        with path.open(encoding="utf-8") as handle:
            payload = json.load(handle)
    except (json.JSONDecodeError, OSError):
        raise ReportError("REPORT_INVALID", "报告无法解析。", 422)
    return validate_report(payload)


def export_csv(report_id: Any, payload: dict) -> str:
    _safe_id(report_id)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["case_id", "status", "error", "expected", "predicted"])
    for sample in payload.get("sample_results", []):
        writer.writerow([
            sample.get("case_id", ""),
            sample.get("status", ""),
            sample.get("error") or "",
            json.dumps(sample.get("expected"), ensure_ascii=False, sort_keys=True),
            json.dumps(sample.get("predicted"), ensure_ascii=False, sort_keys=True),
        ])
    return buffer.getvalue()


def compare(root: Path, report_a: Any, report_b: Any) -> dict:
    payload_a = load_report(root, report_a)
    payload_b = load_report(root, report_b)
    return eval_report.compare_reports(payload_a, payload_b)
