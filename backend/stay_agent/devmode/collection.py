"""Live-dataset collection planning (pure, offline, testable).

No network code here. Generates deterministic query variants (广州 only, so the
offline rule parser can score them), describes expected conditions, merges/dedups
the JSONL dataset, and computes how many queries a round should attempt so every
source can be driven to its daily cap.
"""
from __future__ import annotations

import json
from pathlib import Path

PLACE = "广州"


def variants():
    """Deterministic ordered query variants.

    3 nights × 2 room counts × 3 adult counts = 18 scenarios, all in 广州 so
    ``demo_proposal`` can score them offline.  Budget caps are intentionally
    omitted: a ``maxPricePerNight`` filter makes every live supplier return
    empty lists, so budgeted queries would only add zero-quote cases.
    """
    out = []
    for nights in (1, 2, 3):
        for rooms in (1, 2):
            for adults in (1, 2, 3):
                out.append({"place": PLACE, "nights": nights, "rooms": rooms,
                            "adults": adults, "budget_yuan": None})
    return out


def slug(query) -> str:
    base = f"{query['nights']}n{query['rooms']}r{query['adults']}a"
    if query.get("budget_yuan"):
        base += f"-b{query['budget_yuan']}"
    return base


def case_id(query, day=None) -> str:
    suffix = slug(query)
    return f"live-{day}-{suffix}" if day else f"live-{suffix}"


def user_inputs(query) -> list[str]:
    parts = [query["place"], "明天", f"住{query['nights']}晚",
             f"{query['rooms']}间房", f"每房{query['adults']}成人", "无儿童"]
    if query.get("budget_yuan"):
        parts.append(f"每房每晚{query['budget_yuan']}元")
    return [" ".join(parts)]


def expect(query) -> dict:
    data = {"place": query["place"], "place_type": "城市", "nights": query["nights"],
            "rooms": query["rooms"], "adults": query["adults"], "children_count": 0}
    if query.get("budget_yuan"):
        data["budget_fen"] = int(query["budget_yuan"]) * 100
    return data


def build_case(query, availability, prices_fen, captured_at, day=None,
               source_status=None, expected=None) -> dict:
    quotes = [{"id": f"{case_id(query, day)}-q{i+1}", "fen": int(fen),
               "score": None, "reviews": None} for i, fen in enumerate(prices_fen)]
    case = {
        "case_id": case_id(query, day),
        "user_inputs": user_inputs(query),
        "expect": expect(query),
        "sources": {name: bool(availability.get(name)) for name in ("rollinggo", "tuniu", "flyai")},
        "quotes": quotes,
        "live_observed": True,
        "captured_at": captured_at,
        "variant": {k: query.get(k) for k in ("nights", "rooms", "adults", "budget_yuan")},
    }
    if source_status is not None:
        case["source_status"] = {name: str(status) for name, status in source_status.items()}
    if expected is not None:
        case["expected_sources"] = list(expected)
    return case


def read_case_ids(path) -> set[str]:
    path = Path(path)
    if not path.is_file():
        return set()
    ids = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        try:
            record = json.loads(stripped)
        except ValueError:
            continue
        if isinstance(record, dict) and record.get("case_id"):
            ids.add(record["case_id"])
    return ids


def append_case(path, case) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(case, ensure_ascii=False) + "\n")


def pending_variants(existing_ids, day=None) -> list[dict]:
    return [variant for variant in variants()
            if case_id(variant, day) not in existing_ids]


def plan_round(existing_ids, needed, remaining, hard_cap, day=None) -> list[dict]:
    """Queries this round so the largest source cap can be exhausted.

    ``remaining`` maps source -> calls left today. We attempt up to
    ``min(needed, max(remaining), hard_cap, len(pending))`` unseen queries;
    each query then only calls sources that still have quota left.  ``day``
    scopes case identity to the check-in date so the same scenario can be
    re-observed on later days as a new, priced case.
    """
    per_source_max = max(remaining.values()) if remaining else 0
    pending = pending_variants(existing_ids, day)
    limit = max(0, min(int(needed), int(per_source_max), int(hard_cap), len(pending)))
    return pending[:limit]


def load_state(path, today) -> dict:
    path = Path(path)
    state = {"date": today, "counts": {}}
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and loaded.get("date") == today:
                state["counts"] = dict(loaded.get("counts") or {})
        except ValueError:
            pass
    return state


def save_state(path, state) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def source_remaining(state, caps) -> dict:
    counts = state.get("counts", {})
    return {name: max(0, int(cap) - int(counts.get(name, 0))) for name, cap in caps.items()}
