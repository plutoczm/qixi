"""EV5/D: human-review pipeline tests (offline, no external calls)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from stay_agent.devmode import eval_datasets as ed
from stay_agent.devmode import eval_review as rv

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = ROOT / "datasets" / "evaluation"


@pytest.fixture(scope="module")
def dev_records():
    return ed.load_dataset("requirement", PUBLIC / "requirement.dev.jsonl", allowed_root=PUBLIC)


def _decision(case_id, choice, **extra):
    base = {
        "case_id": case_id,
        "decision": choice,
        "reviewer": "reviewer-A",
        "reviewed_at": "2026-12-04T20:00:00+08:00",
        "reason": "checked against request",
    }
    base.update(extra)
    return base


def test_build_queue_covers_every_record(dev_records):
    queue = rv.build_queue(dev_records, kind="requirement")
    assert len(queue) == len(dev_records)
    assert {q["case_id"] for q in queue} == {r["case_id"] for r in dev_records}
    assert all(q["decision"] == "pending" for q in queue)
    assert all(q["review_version"] == rv.REVIEW_VERSION for q in queue)
    assert queue[0]["expected_snapshot"] == dev_records[0]["expected"]


def test_repeated_review_keeps_prior_signed_gold(dev_records):
    reviewed, summary = rv.apply_decisions(dev_records, [_decision(dev_records[0]["case_id"], "reject")])
    assert reviewed[1:] == list(dev_records[1:])
    assert summary["gold"] == len(dev_records) - 1
    assert summary["pending"] == len(dev_records) - 1


def test_apply_accept_modify_reject_and_gold(generated_requirements):
    dev_records, _ = generated_requirements
    ids = [r["case_id"] for r in dev_records]
    decisions = [
        _decision(ids[0], "accept"),
        _decision(ids[1], "modify", expected_patch={"nights": 2}),
        _decision(ids[2], "reject"),
    ]
    reviewed, summary = rv.apply_decisions(dev_records, decisions)
    by_id = {r["case_id"]: r for r in reviewed}
    assert by_id[ids[0]]["review_status"] == "human_reviewed"
    assert by_id[ids[1]]["review_status"] == "human_reviewed"
    assert by_id[ids[1]]["expected"]["nights"] == 2
    assert by_id[ids[2]]["review_status"] == "rejected"
    assert by_id[ids[3]]["review_status"] == dev_records[3]["review_status"]  # untouched
    assert summary["accepted"] == 1 and summary["modified"] == 1 and summary["rejected"] == 1
    assert summary["gold"] == 2
    assert summary["pending"] == len(dev_records) - 3


def test_apply_does_not_mutate_input(dev_records):
    original = copy.deepcopy(dev_records)
    ids = [r["case_id"] for r in dev_records]
    rv.apply_decisions(dev_records, [_decision(ids[0], "modify", expected_patch={"rooms": 9})])
    assert dev_records == original


def test_unknown_case_id_rejected(dev_records):
    with pytest.raises(rv.ReviewError) as info:
        rv.apply_decisions(dev_records, [_decision("does-not-exist", "accept")])
    assert info.value.code == "UNKNOWN_CASE_ID"


def test_invalid_decision_rejected(dev_records):
    ids = [r["case_id"] for r in dev_records]
    with pytest.raises(rv.ReviewError) as info:
        rv.apply_decisions(dev_records, [_decision(ids[0], "approve")])
    assert info.value.code == "INVALID_DECISION"


def test_missing_reviewer_rejected(dev_records):
    ids = [r["case_id"] for r in dev_records]
    bad = _decision(ids[0], "accept")
    bad["reviewer"] = ""
    with pytest.raises(rv.ReviewError) as info:
        rv.apply_decisions(dev_records, [bad])
    assert info.value.code == "MISSING_FIELD"


def test_modify_requires_patch(dev_records):
    ids = [r["case_id"] for r in dev_records]
    with pytest.raises(rv.ReviewError) as info:
        rv.apply_decisions(dev_records, [_decision(ids[0], "modify")])
    assert info.value.code == "MISSING_FIELD"


def test_roundtrip_write_read(tmp_path, dev_records):
    out = tmp_path / "reviewed.jsonl"
    reviewed, _ = rv.apply_decisions(dev_records[:5], [_decision(dev_records[0]["case_id"], "accept")])
    rv.write_records(out, reviewed)
    back = rv.read_records(out)
    assert len(back) == 5
    assert back[0]["review_status"] == "human_reviewed"


def test_load_decisions_json_and_jsonl(tmp_path, dev_records):
    cid = dev_records[0]["case_id"]
    jpath = tmp_path / "d.json"
    jpath.write_text(json.dumps([_decision(cid, "accept")]), encoding="utf-8")
    assert rv.load_decisions(jpath)[0]["case_id"] == cid
    lpath = tmp_path / "d.jsonl"
    lpath.write_text(json.dumps(_decision(cid, "accept")) + "\n", encoding="utf-8")
    assert rv.load_decisions(lpath)[0]["decision"] == "accept"
