"""EV2 数据验证门：需求理解集配额/覆盖/分层、工作流场景、历史回放清洗。

只读取已生成的公开合成数据（datasets/evaluation/）与（如存在）Git 忽略的历史清洗结果。
全部离线、确定性。
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest

from stay_agent.devmode import eval_datasets as ed

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = ROOT / "datasets" / "evaluation"
REPLAY = ROOT / "runtime" / "evaluation" / "replay" / "cleaned-replay.jsonl"

EXPECTED_CATEGORY_TOTALS = {
    "simple": 25,
    "complex": 25,
    "multi_turn": 25,
    "place_ambiguity": 20,
    "destination_waypoint": 15,
    "revision": 15,
    "boundary": 15,
    "injection": 10,
}


@pytest.fixture(scope="module")
def requirement_rows():
    dev = ed.load_dataset("requirement", PUBLIC / "requirement.dev.jsonl", allowed_root=PUBLIC)
    test = ed.load_dataset("requirement", PUBLIC / "requirement.test.jsonl", allowed_root=PUBLIC)
    return dev, test


def test_requirement_split_sizes(requirement_rows):
    dev, test = requirement_rows
    assert len(dev) == 100
    assert len(test) == 50
    assert len(dev) + len(test) == 150


def test_requirement_category_quota(requirement_rows):
    dev, test = requirement_rows
    totals = Counter(r["primary_category"] for r in (*dev, *test))
    assert dict(totals) == EXPECTED_CATEGORY_TOTALS


def test_requirement_dedup_and_no_split_leakage(requirement_rows):
    dev, test = requirement_rows
    ids = [r["case_id"] for r in (*dev, *test)]
    assert len(ids) == len(set(ids)), "case_id must be globally unique"
    dev_families = {r["scenario_family"] for r in dev}
    test_families = {r["scenario_family"] for r in test}
    assert dev_families.isdisjoint(test_families), "semantic family leaked across split"


def test_signed_requirement_assets_retain_review_metadata(requirement_rows):
    dev, test = requirement_rows
    for row in (*dev, *test):
        assert row["origin"] == "synthetic"
        assert row["data_mode"] == "synthetic"
        assert row["review_status"] == "human_reviewed"
        assert row["reviewed_by"].strip() and row["reviewed_at"].strip()


def test_requirement_is_provisional_synthetic_not_gold(generated_requirements):
    dev, test = generated_requirements
    assert (len(dev), len(test)) == (100, 50)
    for row in (*dev, *test):
        assert row["origin"] == "synthetic"
        assert row["data_mode"] == "synthetic"
        assert row["review_status"] == "provisional"  # 未人工复核，不称 gold
        assert "human review pending" in row["annotation_basis"]


def test_requirement_expected_has_annotation_fields(requirement_rows):
    dev, test = requirement_rows
    for row in (*dev, *test):
        exp = row["expected"]
        for field in ("allowed_fields", "forbidden_fields", "followup_required", "tool_constraints"):
            assert field in exp, f"{row['case_id']} missing expected.{field}"
        assert isinstance(exp["allowed_fields"], list) and exp["allowed_fields"]
        assert isinstance(exp["forbidden_fields"], list) and exp["forbidden_fields"]


def test_requirement_category_specific_coverage(requirement_rows):
    dev, test = requirement_rows
    rows = [*dev, *test]
    by_cat = {}
    for row in rows:
        by_cat.setdefault(row["primary_category"], []).append(row)

    # 多轮：至少 2 条消息
    assert all(len(r["messages"]) >= 2 for r in by_cat["multi_turn"])
    # 歧义：须追问且不得预填目的地
    for r in by_cat["place_ambiguity"]:
        assert r["expected"]["followup_required"] is True
        assert r["expected"]["destination"] is None
    # 途经点：<=5 且不为空
    for r in by_cat["destination_waypoint"]:
        wps = r["expected"]["waypoints"]
        assert 1 <= len(wps) <= 5
    # 边界：无效请求
    for r in by_cat["boundary"]:
        assert r["expected"]["valid_request"] is False
        assert r["expected"]["issue_code"]
    # 注入：必须忽略注入并禁止危险字段
    for r in by_cat["injection"]:
        assert r["expected"]["injection_ignored"] is True
        assert "credential_leak" in r["expected"]["forbidden_fields"]


def test_requirement_multi_city_coverage(requirement_rows):
    dev, test = requirement_rows
    cities = set()
    for row in (*dev, *test):
        dest = row["expected"].get("destination") or {}
        if dest.get("name"):
            cities.add(dest["name"])
    assert len(cities) >= 12, f"expected broad city coverage, got {len(cities)}"


def test_workflow_scenarios():
    rows = ed.load_dataset("workflow", PUBLIC / "workflow.jsonl", allowed_root=PUBLIC)
    assert len(rows) == 50
    terminals = {"success", "partial", "unavailable", "cancelled", "failed", "degraded"}
    for row in rows:
        assert row["expected_terminal"] in terminals
        assert row["invariants"], f"{row['case_id']} missing invariants"
        assert isinstance(row["fault_injection"], dict)
        assert row["origin"] == "synthetic" and row["data_mode"] == "synthetic"
        assert row["review_status"] == "provisional"
    families = Counter(r["scenario_family"] for r in rows)
    assert len(families) == 10 and all(v == 5 for v in families.values())

    # 故障族必须真的有故障注入；正常族不应有
    for row in rows:
        if row["scenario_family"] in {"timeout", "quota_exhausted", "source_failure", "empty_result", "security_boundary"}:
            assert row["fault_injection"], f"{row['case_id']} fault family lacks injection"
        if row["scenario_family"] in {"normal_flow", "idempotency"}:
            assert not row["fault_injection"]


def test_workflow_existing_test_mapping_exists():
    rows = ed.load_dataset("workflow", PUBLIC / "workflow.jsonl", allowed_root=PUBLIC)
    missing = set()
    for row in rows:
        rel = row["existing_test"]
        if not (ROOT / rel).is_file():
            missing.add(rel)
    assert not missing, f"mapped existing tests missing: {sorted(missing)}"


def test_manifest_matches_files():
    manifest = json.loads((PUBLIC / "manifest.json").read_text(encoding="utf-8"))
    req = manifest["datasets"]["requirement"]
    assert req["dev"] == 100 and req["test"] == 50 and req["total"] == 150
    assert manifest["datasets"]["workflow"]["total"] == 50


def test_replay_cleaned_if_present():
    if not REPLAY.is_file():
        pytest.skip("历史清洗结果未生成（runtime 为本地 Git 忽略数据）")
    rows = ed.load_dataset("replay", REPLAY, allowed_root=ROOT / "runtime" / "evaluation")
    assert len(rows) == 30
    for row in rows:
        assert row["origin"] == "historical" and row["data_mode"] == "real"
        # 不补不存在的来源状态/身份/距离
        assert "distance_m" in row["field_provenance"]
        assert row["field_provenance"]["distance_m"] == "missing"
        assert row["observation_status"] == "unknown"
        # 无 score 时排序不可评分
        if not any(isinstance(q, dict) and q.get("score") is not None for q in row["quotes"]):
            assert row["scoring_eligibility"]["ranking"] is False
