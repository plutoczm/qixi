"""Bounded live-dataset collector for the developer-mode evaluator.

Runs ONE round: picks unseen query variants within the daily budget, makes
read-only supplier calls with per-source daily caps, appends real cases to the
JSONL dataset, then re-runs the offline evaluation and writes a report. Stops
appending once ``target_cases`` is reached.

Safety: read-only tool calls only (search, never detail/booking/pagination);
per-source daily caps persisted in a state file; Tuniu paced to 5 RPM globally;
every supplier call wrapped so one failing source degrades instead of aborting.
Raw payloads are never printed; only sanitized counts are emitted.

Usage:
    python scripts/live_eval_collect.py --dry-run      # plan only, no network
    python scripts/live_eval_collect.py                # run one live round
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import deque
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

from stay_agent.devmode import collection as col  # noqa: E402
from stay_agent.devmode import evaluation as ev  # noqa: E402

DEFAULT_CONFIG = {
    "target_cases": 192,
    "max_queries_per_round": 30,
    "check_in_offset_days": 1,
    "sources": {"rollinggo": True, "tuniu": True, "flyai": True},
    "caps": {"rollinggo": 30, "tuniu": 20, "flyai": 10},
    "dataset": "runtime/live-eval/dataset/live-dataset.jsonl",
    "state": "runtime/live-eval/dataset/collect_state.json",
    "report": "runtime/live-eval/dataset/live-report.json",
}
CONFIG_PATH = ROOT / "runtime/live-eval/collect_config.json"
_TUNIU_SENDS: deque[float] = deque()
_TUNIU_WINDOW = 60.0


def _load_config():
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.is_file():
        try:
            loaded = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            for key, value in loaded.items():
                if isinstance(value, dict) and isinstance(cfg.get(key), dict):
                    cfg[key].update(value)
                else:
                    cfg[key] = value
        except ValueError:
            pass
    else:
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        CONFIG_PATH.write_text(json.dumps(DEFAULT_CONFIG, ensure_ascii=False, indent=2), encoding="utf-8")
    return cfg


def _pace_tuniu():
    while True:
        now = time.monotonic()
        while _TUNIU_SENDS and _TUNIU_SENDS[0] <= now - _TUNIU_WINDOW:
            _TUNIU_SENDS.popleft()
        if len(_TUNIU_SENDS) < 5:
            return
        time.sleep(max(0.2, _TUNIU_SENDS[0] + _TUNIU_WINDOW + 0.5 - now))


_SOURCE_MIN_INTERVAL = {"rollinggo": 3.0, "flyai": 3.0, "tuniu": 0.0}
_last_call: dict = {}


def _pace_source(name: str) -> None:
    """Space per-source calls so upstream per-minute rate limits are respected."""
    interval = _SOURCE_MIN_INTERVAL.get(name, 0.0)
    last = _last_call.get(name)
    if last is not None and interval > 0:
        wait = interval - (time.monotonic() - last)
        if wait > 0:
            time.sleep(wait)
    _last_call[name] = time.monotonic()


_ROLLINGGO_MAX_REQUESTS = 30          # provider hard cap is 32 per client
_ROLLINGGO_TOTAL_TIMEOUT = 900.0      # a client is retired well before this
_ROLLINGGO_RECREATE_AT = 28
_TUNIU_RECREATE_REQUESTS = 16
_TUNIU_RECREATE_SECONDS = 40.0


def _new_rollinggo_client():
    from stay_agent.providers.data.rollinggo import load_api_key
    from stay_agent.providers.data.rollinggo_client import RollingGoClient

    client = RollingGoClient(load_api_key(), total_timeout=_ROLLINGGO_TOTAL_TIMEOUT,
                             max_requests=_ROLLINGGO_MAX_REQUESTS)
    client.discover()
    return client


def _rollinggo_client(cache):
    entry = cache.get("rollinggo")
    now = time.monotonic()
    if (entry is None
            or entry["client"].request_count >= _ROLLINGGO_RECREATE_AT
            or now - entry["created"] > _ROLLINGGO_TOTAL_TIMEOUT - 60):
        entry = {"client": _new_rollinggo_client(), "created": now}
        cache["rollinggo"] = entry
    return entry["client"]


def _collect_rollinggo(query, check_in, check_out, cache):
    args = {
        "originQuery": col.user_inputs(query)[0], "place": "广州 中国", "placeType": "城市",
        "checkInParam": {"adultCount": query["adults"], "checkInDate": check_in.isoformat(),
                         "stayNights": query["nights"]},
        "size": 5,
    }
    if query.get("budget_yuan"):
        args["hotelTags"] = {"maxPricePerNight": query["budget_yuan"]}

    def attempt():
        from stay_agent.providers.data.rollinggo import business_summary

        result = _rollinggo_client(cache).call_tool("searchHotels", args)
        if result.get("isError"):
            return []
        summary = business_summary(result)
        if summary.get("provider_success") is False:
            return []
        prices = []
        for hotel in summary.get("hotels", []):
            lowest = (hotel.get("search_price") or {}).get("lowestPrice")
            if isinstance(lowest, (int, float)):
                prices.append(int(round(float(lowest) * 100)))
        return prices

    try:
        return attempt()
    except Exception:
        # A per-client request budget/deadline or expired session: retire and retry once.
        cache.pop("rollinggo", None)
        return attempt()



def _collect_flyai(query, check_in, check_out, cache):
    from stay_agent.providers.data.flyai_client import FlyAICliClient, load_key

    client = FlyAICliClient(load_key(), max_requests=1, timeout=90)
    args = {"destName": "广州", "checkInDate": check_in.isoformat(),
            "checkOutDate": check_out.isoformat()}
    if query.get("budget_yuan"):
        args["maxPrice"] = query["budget_yuan"]
    payload = client.call_tool("search_hotels", args)
    rows = ((payload.get("data") or {}).get("itemList") or []) if isinstance(payload, dict) else []
    prices = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        price = row.get("price")
        if isinstance(price, (int, float)):
            prices.append(int(round(float(price) * 100)))
        elif isinstance(price, str) and price.startswith("¥"):
            try:
                prices.append(int(round(float(price[1:]) * 100)))
            except ValueError:
                pass
    return prices


def _new_tuniu_provider():
    from stay_agent.providers.data.rollinggo_client import RollingGoError
    from stay_agent.providers.data.tuniu import SEARCH_TOOL, TuniuProvider
    from stay_agent.providers.data.tuniu_mcp import (
        TuniuMCPClient, TuniuConfigurationError, auth_configuration, make_transport,
    )

    mode, _ = auth_configuration()
    if mode != "api_key":
        raise TuniuConfigurationError("AUTH_MODE_NOT_API_KEY")
    raw = make_transport(mode)
    box = {"n": 0}

    def transport(body, headers, timeout):
        if box["n"] >= 400:
            raise RollingGoError("REQUEST_LIMIT")
        request = json.loads(body)
        method = request.get("method")
        allowed = {"initialize", "notifications/initialized", "tools/list", "tools/call"}
        if method not in allowed:
            raise RollingGoError("TOOL_NOT_ALLOWED")
        if method == "tools/call" and (request.get("params") or {}).get("name") != SEARCH_TOOL:
            raise RollingGoError("TOOL_NOT_ALLOWED")
        _pace_tuniu()
        box["n"] += 1
        _TUNIU_SENDS.append(time.monotonic())
        return raw(body, headers, timeout)

    client = TuniuMCPClient(transport=transport)
    available = {item["name"] for item in client._client.discover()
                 if isinstance(item, dict) and isinstance(item.get("name"), str)}
    if SEARCH_TOOL not in available:
        raise TuniuConfigurationError("SEARCH_NOT_ADVERTISED")
    provider = TuniuProvider(lambda name, arguments: client.call_tool(name, arguments),
                             mode="offline_test")
    return provider, client


def _tuniu_provider(cache):
    entry = cache.get("tuniu")
    now = time.monotonic()
    if (entry is None
            or entry["client"].request_count >= _TUNIU_RECREATE_REQUESTS
            or now - entry["created"] > _TUNIU_RECREATE_SECONDS):
        provider, client = _new_tuniu_provider()
        entry = {"provider": provider, "client": client, "created": now}
        cache["tuniu"] = entry
    return entry["provider"]


def _collect_tuniu(query, check_in, check_out, cache):
    from stay_agent.contracts import SearchInput

    search = SearchInput(
        place="广州", place_type="城市", check_in=check_in, check_out=check_out,
        adults=query["adults"], rooms=query["rooms"], children_ages=[],
        budget_fen=(query["budget_yuan"] * 100 if query.get("budget_yuan") else None), limit=6,
    )

    def attempt():
        found = _tuniu_provider(cache).search(search, city="广州")
        return [h.lowest_reference_fen for h in found.hotels if h.lowest_reference_fen is not None]

    try:
        return attempt()
    except Exception:
        # An expired MCP session / client budget: rebuild once with a fresh handshake.
        cache.pop("tuniu", None)
        return attempt()



_COLLECTORS = {"rollinggo": _collect_rollinggo, "tuniu": _collect_tuniu, "flyai": _collect_flyai}


def _plan(cfg, existing_ids, remaining, day=None):
    collected = len(existing_ids)
    target = int(cfg["target_cases"])
    needed = max(0, target - collected)
    hard_cap = int(cfg.get("max_queries_per_round", 30))
    queries = col.plan_round(existing_ids, needed, remaining, hard_cap, day)
    return collected, target, needed, queries


def _error_code(error) -> str:
    code = getattr(error, "code", None)
    if isinstance(code, str) and code:
        return code
    return type(error).__name__


def _parse_day(case_id: str, fallback: str | None = None) -> str | None:
    if isinstance(case_id, str) and case_id.startswith("live-") and len(case_id) >= 15:
        candidate = case_id[5:15]
        try:
            date.fromisoformat(candidate)
        except ValueError:
            return fallback
        return candidate
    return fallback


def _write_records(dataset, records) -> None:
    tmp = dataset.with_suffix(dataset.suffix + ".tmp")
    tmp.write_text("\n".join(json.dumps(record, ensure_ascii=False) for record in records) + "\n",
                   encoding="utf-8")
    tmp.replace(dataset)


def _repair_round(cfg, dataset, state_path, remaining, cache):
    """Re-observe the failing/missing sources of legacy rows, within today's caps.

    Rewrites the JSONL in place, preserving quotes from healthy sources, and adds
    the full per-source status so the evaluator can stop conflating empty with
    failed. Bounded by the same per-source daily caps as a normal round.
    """
    records = []
    for line in dataset.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        record = json.loads(stripped)
        if isinstance(record, dict):
            records.append(record)
    state = col.load_state(state_path, date.today().isoformat())
    consec_fail = {name: 0 for name in cfg["sources"]}
    opened: set = set()
    repaired = 0
    reasons = []
    for record in records:
        status = dict(record.get("source_status") or {})
        seed = record.get("sources") or {}
        for name in ("rollinggo", "tuniu", "flyai"):
            if name not in status and seed.get(name) is True:
                status[name] = "ok"  # a source that contributed before stays known-good
        healthy = all(status.get(name) in ("ok", "empty")
                      for name in ("rollinggo", "tuniu", "flyai"))
        if healthy:
            continue
        variant = record.get("variant") or {}
        if not variant:
            continue
        query = {"place": "广州", "nights": int(variant.get("nights", 1)),
                 "rooms": int(variant.get("rooms", 1)), "adults": int(variant.get("adults", 1)),
                 "budget_yuan": variant.get("budget_yuan")}
        day = _parse_day(record.get("case_id"))
        if not day:
            continue
        check_in = date.fromisoformat(day)
        check_out = check_in + timedelta(days=query["nights"])
        prices = [q["fen"] for q in (record.get("quotes") or []) if isinstance(q, dict) and "fen" in q]
        changed = False
        for name in ("rollinggo", "tuniu", "flyai"):
            if name not in _COLLECTORS or not cfg["sources"].get(name, True):
                continue
            previous = status.get(name)
            if previous in ("ok", "empty"):
                continue
            if remaining.get(name, 0) <= 0:
                status[name] = previous if previous else "error:legacy_unrepaired"
                continue
            if name in opened:
                status[name] = previous if previous else "error:legacy_circuit"
                continue
            try:
                _pace_source(name)
                found = _COLLECTORS[name](query, check_in, check_out, cache)
                consec_fail[name] = 0
                status[name] = "ok" if found else "empty"
                prices.extend(found)
                changed = True
            except Exception as error:  # noqa: BLE001
                code = _error_code(error)
                status[name] = f"error:{code}"
                reasons.append(f"{name}:{code}")
                consec_fail[name] = consec_fail[name] + 1
                if consec_fail[name] >= 6:
                    opened.add(name)
                    reasons.append(f"{name}:circuit_open")
                changed = True
            remaining[name] = remaining.get(name, 0) - 1
            state["counts"][name] = state["counts"].get(name, 0) + 1
        if not changed:
            continue
        seen, unique = set(), []
        for fen in prices:
            if fen not in seen:
                seen.add(fen)
                unique.append(fen)
        record["source_status"] = status
        record["sources"] = {name: status.get(name) == "ok" for name in ("rollinggo", "tuniu", "flyai")}
        record["expected_sources"] = [name for name in ("rollinggo", "tuniu", "flyai")
                                      if name in _COLLECTORS
                                      and status.get(name) not in ("skipped_cap", "disabled", None)]
        record["quotes"] = [{"id": f"{record['case_id']}-q{i+1}", "fen": int(fen),
                             "score": None, "reviews": None} for i, fen in enumerate(unique)]
        repaired += 1
        col.save_state(state_path, state)
        _write_records(dataset, records)
    tmp = dataset.with_suffix(dataset.suffix + ".tmp")
    tmp.write_text("\n".join(json.dumps(record, ensure_ascii=False) for record in records) + "\n",
                   encoding="utf-8")
    tmp.replace(dataset)
    return repaired, reasons


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="plan only, no network")
    parser.add_argument("--max-queries", type=int, default=None, help="override daily_query_budget")
    parser.add_argument("--target", type=int, default=None, help="override target_cases")
    parser.add_argument("--repair", action="store_true",
                        help="re-observe failing/missing sources of existing rows, then re-evaluate")
    args = parser.parse_args(argv)

    cfg = _load_config()
    if args.max_queries is not None:
        cfg["max_queries_per_round"] = args.max_queries
    if args.target is not None:
        cfg["target_cases"] = args.target
    dataset = ROOT / cfg["dataset"]
    state_path = ROOT / cfg["state"]
    today = date.today().isoformat()
    check_in = date.today() + timedelta(days=int(cfg["check_in_offset_days"]))
    day = check_in.isoformat()
    existing_ids = col.read_case_ids(dataset)
    state = col.load_state(state_path, today)
    remaining = col.source_remaining(state, cfg["caps"])

    if args.repair:
        if args.dry_run:
            rows = [json.loads(line) for line in dataset.read_text(encoding="utf-8").splitlines() if line.strip()]
            candidates = sum(1 for r in rows
                             if not (r.get("source_status")
                                     and all(v in ("ok", "empty") for v in r["source_status"].values())))
            print(json.dumps({"status": "repair_dry_run", "rows": len(rows),
                              "candidates": candidates, "remaining_today": remaining},
                             ensure_ascii=False, indent=2))
            return 0
        cache: dict = {}
        repaired, reasons = _repair_round(cfg, dataset, state_path, remaining, cache)
        report = ev.evaluate_file(dataset)
        (ROOT / cfg["report"]).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({
            "status": "repair_complete", "repaired": repaired,
            "degrade_reasons": reasons,
            "remaining_today": remaining,
            "end_to_end": report["end_to_end"], "source_health": report.get("source_health"),
            "cases": report["cases"],
        }, ensure_ascii=False, indent=2))
        return 0

    collected, target, needed, queries = _plan(cfg, existing_ids, remaining, day)

    plan = [{"case_id": col.case_id(q, day), "user_inputs": col.user_inputs(q)} for q in queries]
    base = {"collected": collected, "target": target, "needed": needed,
            "round_queries": len(queries), "sources": cfg["sources"],
            "remaining_today": remaining, "plan": plan}
    if collected >= target:
        print(json.dumps({**base, "status": "target_already_reached"}, ensure_ascii=False, indent=2))
        return 0
    if args.dry_run:
        print(json.dumps({**base, "status": "dry_run"}, ensure_ascii=False, indent=2))
        return 0

    cache: dict = {}
    appended = 0
    zero_queries = 0
    per_source = {name: 0 for name in cfg["sources"]}
    consec_fail = {name: 0 for name in cfg["sources"]}
    opened: set = set()
    reasons = []
    for query in queries:
        availability, statuses, prices = {}, {}, []
        for name, enabled in cfg["sources"].items():
            if not enabled:
                statuses[name] = "disabled"
                continue
            if name not in _COLLECTORS:
                continue
            if remaining.get(name, 0) <= 0:
                statuses[name] = "skipped_cap"
                availability[name] = False
                continue
            if name in opened:
                statuses[name] = "skipped_circuit"
                availability[name] = False
                continue
            check_out = check_in + timedelta(days=query["nights"])
            try:
                _pace_source(name)
                found = _COLLECTORS[name](query, check_in, check_out, cache)
                consec_fail[name] = 0
                statuses[name] = "ok" if found else "empty"
            except Exception as error:  # noqa: BLE001 - degrade, never abort the round
                code = _error_code(error)
                statuses[name] = f"error:{code}"
                reasons.append(f"{name}:{code}")
                consec_fail[name] = consec_fail[name] + 1
                if consec_fail[name] >= 6:
                    opened.add(name)
                    reasons.append(f"{name}:circuit_open")
                found = []
            remaining[name] = remaining.get(name, 0) - 1
            state["counts"][name] = state["counts"].get(name, 0) + 1
            per_source[name] += 1
            availability[name] = bool(found)
            prices.extend(found)
        if not prices:
            zero_queries += 1
            col.save_state(state_path, state)
            continue
        expected = [name for name, status in statuses.items()
                    if name in _COLLECTORS and status not in ("skipped_cap", "disabled")]
        case = col.build_case(query, availability, prices,
                              datetime.now().astimezone().isoformat(), day,
                              source_status=statuses, expected=expected)
        col.append_case(dataset, case)
        collected += 1
        appended += 1
        col.save_state(state_path, state)
        if collected >= target:
            break

    report = ev.evaluate_file(dataset)
    (ROOT / cfg["report"]).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "status": "round_complete", "appended": appended, "collected": collected,
        "target": target, "target_reached": collected >= target,
        "per_source_calls": per_source, "degrade_reasons": reasons,
        "zero_queries": zero_queries,
        "end_to_end": report["end_to_end"], "cases": report["cases"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    raise SystemExit(main())
