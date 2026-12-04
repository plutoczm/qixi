"""Versioned evaluation datasets: schemas, strict loading and path isolation.

EV1 / S12.50. Three dataset kinds stay strictly separate and are never mixed:

* ``requirement`` -- requirement-understanding reference benchmark. Synthetic and
  publicly shareable, lives under ``datasets/evaluation/``.
* ``replay`` -- historical supplier observations. Real observation data, kept
  under the git-ignored ``runtime/evaluation/``; never committed or published.
* ``workflow`` -- synthetic workflow-reliability scenarios. Public synthetic,
  lives under ``datasets/evaluation/``.

This module only reads/validates/writes JSONL records. It never contacts a
provider, model or database, and it never rewrites an original capture.
``load_dataset`` is the single strict entry point: it rejects malformed records,
duplicate ids, wrong origin/source, illegal paths, schema-version drift and
dev/test split leakage *before* any evaluation is allowed to run.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any, Iterable, Mapping

SCHEMA_VERSION = "xunqi.eval.datasets.v1"

KINDS: tuple[str, ...] = ("requirement", "replay", "workflow")

REVIEW_STATES = {"human_reviewed", "auto_assisted", "provisional", "unknown"}
DATA_MODES = {"synthetic", "real", "unknown"}
ALLOWED_SOURCES = ("rollinggo", "tuniu", "flyai")
SPLITS = {"dev", "test"}

# Highest-precedence repo root (backend/stay_agent/devmode -> repo root).
ROOT = Path(__file__).resolve().parents[3]
PUBLIC_ROOT = ROOT / "datasets" / "evaluation"
REAL_ROOT = ROOT / "runtime" / "evaluation"

DEFAULT_ROOTS: dict[str, Path] = {
    "requirement": PUBLIC_ROOT,
    "workflow": PUBLIC_ROOT,
    "replay": REAL_ROOT,
}

# Fields that must be present and non-empty for each kind.
REQUIRED: dict[str, tuple[str, ...]] = {
    "requirement": (
        "schema_version",
        "dataset_version",
        "case_id",
        "scenario_family",
        "primary_category",
        "tags",
        "origin",
        "data_mode",
        "split",
        "messages",
        "reference_date",
        "timezone",
        "expected",
        "annotation_basis",
        "review_status",
    ),
    "replay": (
        "schema_version",
        "dataset_version",
        "case_id",
        "origin",
        "data_mode",
        "source_refs",
        "captured_at",
        "source_status",
        "quotes",
        "scoring_eligibility",
        "field_provenance",
        "review_status",
    ),
    "workflow": (
        "schema_version",
        "dataset_version",
        "case_id",
        "scenario_family",
        "origin",
        "data_mode",
        "fault_injection",
        "expected_terminal",
        "expected_tool_calls",
        "invariants",
        "review_status",
    ),
}


class DatasetError(ValueError):
    """Raised by :func:`load_dataset` / :func:`write_dataset` on any violation."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


def dataset_roots() -> dict[str, Path]:
    """Return the default on-disk root for each dataset kind."""
    return dict(DEFAULT_ROOTS)


def _nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _validate_origin(kind: str, origin: str, data_mode: str) -> list[tuple[str, str]]:
    problems: list[tuple[str, str]] = []
    if kind == "replay":
        if origin != "historical":
            problems.append(("WRONG_ORIGIN", f"replay origin must be 'historical', got {origin!r}"))
        if data_mode == "synthetic":
            problems.append(("WRONG_ORIGIN", "replay data_mode must not be 'synthetic'"))
    elif kind == "workflow":
        if origin != "synthetic":
            problems.append(("WRONG_ORIGIN", f"workflow origin must be 'synthetic', got {origin!r}"))
        if data_mode != "synthetic":
            problems.append(("WRONG_ORIGIN", "workflow data_mode must be 'synthetic'"))
    else:  # requirement: synthetic or human-authored reference, never 'real model run'
        if origin not in {"synthetic", "template", "human"}:
            problems.append(("WRONG_ORIGIN", f"requirement origin {origin!r} not allowed"))
    return problems


def _validate_sources(kind: str, record: Mapping[str, Any]) -> list[tuple[str, str]]:
    problems: list[tuple[str, str]] = []
    if kind == "replay":
        status = record.get("source_status")
        if not isinstance(status, Mapping):
            problems.append(("INVALID_FIELD", "replay.source_status must be an object"))
        else:
            for source in status:
                if source not in ALLOWED_SOURCES:
                    problems.append(("UNKNOWN_SOURCE", f"unknown source in source_status: {source!r}"))
        refs = record.get("source_refs")
        if not isinstance(refs, list) or not refs:
            problems.append(("INVALID_FIELD", "replay.source_refs must be a non-empty list"))
    return problems


def validate_record(kind: str, record: Mapping[str, Any]) -> list[tuple[str, str]]:
    """Return a list of ``(code, message)`` problems; empty means valid."""
    if kind not in KINDS:
        return [("UNKNOWN_KIND", f"unknown dataset kind {kind!r}")]
    if not isinstance(record, Mapping):
        return [("INVALID_RECORD", "record must be a JSON object")]

    problems: list[tuple[str, str]] = []

    for field in REQUIRED[kind]:
        if field not in record:
            problems.append(("MISSING_FIELD", f"missing required field {field!r}"))
        elif record[field] is None:
            problems.append(("MISSING_FIELD", f"field {field!r} is null"))

    for text_field in ("case_id", "dataset_version", "scenario_family", "origin", "data_mode"):
        if text_field in record and not _nonempty_str(record[text_field]):
            problems.append(("INVALID_FIELD", f"{text_field} must be a non-empty string"))

    if record.get("schema_version") != SCHEMA_VERSION:
        problems.append(
            ("SCHEMA_VERSION_MISMATCH", f"expected {SCHEMA_VERSION!r}, got {record.get('schema_version')!r}")
        )

    if "review_status" in record and record["review_status"] not in REVIEW_STATES:
        problems.append(("INVALID_ENUM", f"review_status {record['review_status']!r} not allowed"))
    if "data_mode" in record and record["data_mode"] not in DATA_MODES:
        problems.append(("INVALID_ENUM", f"data_mode {record['data_mode']!r} not allowed"))
    if "split" in record and record["split"] not in SPLITS:
        problems.append(("INVALID_ENUM", f"split {record['split']!r} not allowed"))

    problems.extend(_validate_origin(kind, record.get("origin", ""), record.get("data_mode", "")))
    problems.extend(_validate_sources(kind, record))
    return problems


def _iter_jsonl(path: Path) -> Iterable[tuple[int, Any]]:
    with path.open("r", encoding="utf-8") as handle:
        for lineno, line in enumerate(handle, start=1):
            text = line.strip()
            if not text:
                continue
            try:
                yield lineno, json.loads(text)
            except json.JSONDecodeError as exc:
                raise DatasetError("INVALID_RECORD", f"{path.name}:{lineno} invalid JSON: {exc}") from exc


def _check_split_isolation(records: list[Mapping[str, Any]]) -> None:
    families: dict[str, set[str]] = {}
    for record in records:
        family = record.get("scenario_family")
        split = record.get("split")
        if isinstance(family, str) and split in SPLITS:
            families.setdefault(family, set()).add(split)
    leaked = sorted(name for name, splits in families.items() if len(splits) > 1)
    if leaked:
        raise DatasetError(
            "SPLIT_LEAKAGE",
            f"scenario families appear in both dev and test splits: {leaked}",
        )


def load_dataset(kind: str, path: str | os.PathLike[str], *, allowed_root: str | os.PathLike[str]) -> tuple[dict, ...]:
    """Strictly load and validate a JSONL dataset.

    ``path`` must resolve inside ``allowed_root``; crossing that boundary raises
    ``PATH_NOT_ALLOWED`` before the file is read. Every record must pass
    :func:`validate_record`; duplicate ``case_id`` or dev/test leakage abort the
    whole load.
    """
    if kind not in KINDS:
        raise DatasetError("UNKNOWN_KIND", f"unknown dataset kind {kind!r}")

    root = Path(allowed_root).expanduser().resolve()
    dataset_path = Path(path).expanduser().resolve()
    if not dataset_path.is_relative_to(root):
        raise DatasetError("PATH_NOT_ALLOWED", f"{dataset_path} is outside allowed root {root}")
    if not dataset_path.is_file():
        raise DatasetError("FILE_NOT_FOUND", f"dataset not found: {dataset_path}")

    records: list[dict] = []
    seen: set[str] = set()
    for lineno, raw in _iter_jsonl(dataset_path):
        if not isinstance(raw, dict):
            raise DatasetError("INVALID_RECORD", f"{dataset_path.name}:{lineno} record is not an object")
        problems = validate_record(kind, raw)
        if problems:
            code, message = problems[0]
            raise DatasetError(code, f"{dataset_path.name}:{lineno} {message}")
        case_id = raw["case_id"]
        if case_id in seen:
            raise DatasetError("DUPLICATE_CASE_ID", f"{dataset_path.name}:{lineno} duplicate case_id {case_id!r}")
        seen.add(case_id)
        records.append(raw)

    _check_split_isolation(records)
    return tuple(records)


def summarize(kind: str, records: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Return deterministic counts for an already-validated record list."""
    rows = list(records)
    by_split: dict[str, int] = {}
    by_origin: dict[str, int] = {}
    by_data_mode: dict[str, int] = {}
    by_review: dict[str, int] = {}
    families: set[str] = set()
    for record in rows:
        if record.get("split") in SPLITS:
            by_split[record["split"]] = by_split.get(record["split"], 0) + 1
        origin = str(record.get("origin"))
        by_origin[origin] = by_origin.get(origin, 0) + 1
        mode = str(record.get("data_mode"))
        by_data_mode[mode] = by_data_mode.get(mode, 0) + 1
        review = str(record.get("review_status"))
        by_review[review] = by_review.get(review, 0) + 1
        if isinstance(record.get("scenario_family"), str):
            families.add(record["scenario_family"])
    return {
        "kind": kind,
        "schema_version": SCHEMA_VERSION,
        "records": len(rows),
        "scenario_families": len(families),
        "by_split": dict(sorted(by_split.items())),
        "by_origin": dict(sorted(by_origin.items())),
        "by_data_mode": dict(sorted(by_data_mode.items())),
        "by_review_status": dict(sorted(by_review.items())),
    }


def write_dataset(
    kind: str,
    path: str | os.PathLike[str],
    records: Iterable[Mapping[str, Any]],
    *,
    allowed_root: str | os.PathLike[str],
) -> int:
    """Validate the whole batch, then atomically write it as JSONL.

    Returns the number of records written. Real ``replay`` data can only be
    written under its (git-ignored) root; attempting to write it under the public
    root raises ``PATH_NOT_ALLOWED`` via the boundary check below.
    """
    if kind not in KINDS:
        raise DatasetError("UNKNOWN_KIND", f"unknown dataset kind {kind!r}")

    root = Path(allowed_root).expanduser().resolve()
    target = Path(path).expanduser().resolve()
    if not target.is_relative_to(root):
        raise DatasetError("PATH_NOT_ALLOWED", f"{target} is outside allowed root {root}")

    rows = [dict(record) for record in records]
    seen: set[str] = set()
    for index, record in enumerate(rows, start=1):
        problems = validate_record(kind, record)
        if problems:
            code, message = problems[0]
            raise DatasetError(code, f"record {index}: {message}")
        case_id = record["case_id"]
        if case_id in seen:
            raise DatasetError("DUPLICATE_CASE_ID", f"record {index}: duplicate case_id {case_id!r}")
        seen.add(case_id)
    _check_split_isolation(rows)

    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            for record in rows:
                handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True))
                handle.write("\n")
        os.replace(tmp_name, target)
    except BaseException:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise
    return len(rows)
