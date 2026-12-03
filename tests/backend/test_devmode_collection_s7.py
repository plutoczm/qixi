"""Developer-mode: pure collection-planning logic (live-dataset helper)."""
from stay_agent.devmode import collection as col


def test_variants_are_unique_and_city_scoped():
    variants = col.variants()
    ids = [col.case_id(v) for v in variants]
    assert len(ids) == len(set(ids))
    assert all(v["place"] == "广州" for v in variants)
    assert len(variants) == 18


def test_user_inputs_and_expect():
    query = {"place": "广州", "nights": 2, "rooms": 1, "adults": 2, "budget_yuan": 800}
    assert col.user_inputs(query) == ["广州 明天 住2晚 1间房 每房2成人 无儿童 每房每晚800元"]
    exp = col.expect(query)
    assert exp["nights"] == 2 and exp["rooms"] == 1 and exp["adults"] == 2
    assert exp["budget_fen"] == 80000


def test_expect_without_budget_has_no_budget_key():
    exp = col.expect({"place": "广州", "nights": 1, "rooms": 1, "adults": 1, "budget_yuan": None})
    assert "budget_fen" not in exp


def test_build_case_quotes_and_sources():
    query = {"place": "广州", "nights": 1, "rooms": 1, "adults": 2, "budget_yuan": None}
    case = col.build_case(query, {"rollinggo": True, "tuniu": False, "flyai": True},
                          [34100, 37000], "2026-12-02T12:00:00+08:00")
    assert case["sources"] == {"rollinggo": True, "tuniu": False, "flyai": True}
    assert [q["fen"] for q in case["quotes"]] == [34100, 37000]
    assert case["live_observed"] is True
    assert case["case_id"].startswith("live-")


def test_plan_round_exhausts_largest_cap():
    remaining = {"rollinggo": 30, "tuniu": 20, "flyai": 10}
    plan = col.plan_round(set(), needed=1000, remaining=remaining, hard_cap=30)
    assert len(plan) == 18  # bounded by available variants (large caps)


def test_plan_round_respects_needed_and_hard_cap():
    remaining = {"rollinggo": 30, "tuniu": 20, "flyai": 10}
    assert len(col.plan_round(set(), needed=5, remaining=remaining, hard_cap=30)) == 5
    assert len(col.plan_round(set(), needed=1000, remaining=remaining, hard_cap=12)) == 12


def test_plan_round_zero_when_all_caps_used():
    remaining = {"rollinggo": 0, "tuniu": 0, "flyai": 0}
    assert col.plan_round(set(), needed=100, remaining=remaining, hard_cap=30) == []


def test_plan_round_skips_existing_ids():
    existing = {col.case_id(col.variants()[0])}
    plan = col.plan_round(existing, needed=1000, remaining={"rollinggo": 30}, hard_cap=30)
    assert col.case_id(plan[0]) != col.case_id(col.variants()[0])


def test_state_resets_on_new_day(tmp_path):
    path = tmp_path / "state.json"
    col.save_state(path, {"date": "2026-12-01", "counts": {"rollinggo": 5}})
    same = col.load_state(path, "2026-12-01")
    assert same["counts"] == {"rollinggo": 5}
    fresh = col.load_state(path, "2026-12-02")
    assert fresh["counts"] == {}


def test_source_remaining():
    state = {"counts": {"rollinggo": 3, "tuniu": 20, "flyai": 1}}
    remaining = col.source_remaining(state, {"rollinggo": 30, "tuniu": 20, "flyai": 10})
    assert remaining == {"rollinggo": 27, "tuniu": 0, "flyai": 9}


def test_day_scoped_case_ids_accumulate():
    query = col.variants()[0]
    base = col.case_id(query)
    d1 = col.case_id(query, "2026-12-02")
    d2 = col.case_id(query, "2026-12-03")
    assert d1 != base and d2 != base and d1 != d2
    # a case captured on 2026-12-02 must not hide the same scenario on 2026-12-03
    existing = {d1}
    plan = col.plan_round(existing, needed=1000, remaining={"rollinggo": 30}, hard_cap=30, day="2026-12-03")
    assert col.case_id(plan[0], "2026-12-03") != d1
    assert plan[0] == query


def test_read_case_ids_and_append(tmp_path):
    path = tmp_path / "live-dataset.jsonl"
    assert col.read_case_ids(path) == set()
    col.append_case(path, {"case_id": "live-a"})
    col.append_case(path, {"case_id": "live-b"})
    assert col.read_case_ids(path) == {"live-a", "live-b"}


def test_build_case_records_source_status_and_expected():
    query = {"place": "广州", "nights": 1, "rooms": 1, "adults": 2, "budget_yuan": None}
    status = {"rollinggo": "ok", "tuniu": "empty", "flyai": "skipped_cap"}
    case = col.build_case(query, {"rollinggo": True, "tuniu": False, "flyai": False},
                          [30000], "2026-12-03T12:00:00+08:00", day="2026-12-03",
                          source_status=status, expected=["rollinggo", "tuniu"])
    assert case["source_status"] == status
    assert case["expected_sources"] == ["rollinggo", "tuniu"]
    # legacy cases without status stay valid (no extra keys)
    legacy = col.build_case(query, {"rollinggo": True}, [100], "t")
    assert "source_status" not in legacy and "expected_sources" not in legacy
