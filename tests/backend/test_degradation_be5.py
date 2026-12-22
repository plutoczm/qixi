"""BE5 / S12.44: source degradation & error classification (synthetic, offline)."""
from datetime import date

import pytest

from stay_agent.contracts import SearchInput
from stay_agent.multi_source import (
    MultiSourceOrchestrator,
    MultiSourceRequest,
    SourceCandidate,
    SourceFailure,
    SourceResult,
)


@pytest.fixture(autouse=True)
def fixed_search_date(monkeypatch):
    monkeypatch.setattr("stay_agent.contracts.china_today", lambda: date(2026, 12, 20))


def query() -> SearchInput:
    return SearchInput(place="上海", check_in=date(2026, 12, 20), check_out=date(2026, 12, 21))


def candidate(source_id: str) -> SourceCandidate:
    return SourceCandidate(
        source_id=source_id,
        source_hotel_id="h1",
        name="测试酒店",
        currency="CNY",
        price_scope="supplier_display_quote",
        observed_at="2026-12-20T00:00:00+08:00",
    )


def orchestrator(adapters):
    return MultiSourceOrchestrator(adapters, clock=lambda: 1000.0, deadline_seconds=60.0)


def run(adapters, sources):
    return orchestrator(adapters).run(
        MultiSourceRequest(query=query(), sources=sources, revision=1), commit=False
    )


def test_one_source_fails_other_complete_keeps_both():
    adapters = {
        "a": lambda q, ctx: (_ for _ in ()).throw(SourceFailure("REQUEST_LIMIT")),
        "b": lambda q, ctx: SourceResult(id="b", status="complete", candidates=[candidate("b")]),
    }
    result = run(adapters, ["a", "b"])
    by_id = {s.id: s for s in result.sources}
    assert by_id["a"].status == "unavailable"
    assert by_id["a"].unavailable_reason == "REQUEST_LIMIT"
    assert by_id["b"].status == "complete"
    assert len(by_id["b"].candidates) == 1
    assert result.merged is None


def test_all_sources_fail_marked_unavailable_no_demo_backfill():
    adapters = {
        "a": lambda q, ctx: (_ for _ in ()).throw(SourceFailure("TIMEOUT")),
        "b": lambda q, ctx: (_ for _ in ()).throw(SourceFailure("RATE_LIMITED")),
    }
    result = run(adapters, ["a", "b"])
    assert {s.status for s in result.sources} == {"unavailable"}
    assert all(not s.candidates for s in result.sources)
    assert result.merged is None


def test_empty_result_is_complete_not_an_error():
    adapters = {"a": lambda q, ctx: SourceResult(id="a", status="complete", candidates=[])}
    result = run(adapters, ["a"])
    only = result.sources[0]
    assert only.status == "complete"
    assert only.unavailable_reason is None
    assert only.candidates == []


@pytest.mark.parametrize("code", ["TIMEOUT", "RATE_LIMITED", "AUTHENTICATION_FAILED", "INVALID_DATA"])
def test_safe_error_codes_surface_verbatim(code):
    adapters = {"a": lambda q, ctx: (_ for _ in ()).throw(SourceFailure(code))}
    only = run(adapters, ["a"]).sources[0]
    assert only.status == "unavailable"
    assert only.unavailable_reason == code


def test_unknown_exception_is_client_error_not_supplier_text():
    def boom(q, ctx):
        raise RuntimeError("secret upstream detail: should never leak")

    only = run({"a": boom}, ["a"]).sources[0]
    assert only.status == "unavailable"
    assert only.unavailable_reason == "CLIENT_ERROR"


def test_completed_source_becomes_cancelled_when_token_set():
    import threading

    adapters = {"a": lambda q, ctx: SourceResult(id="a", status="complete", candidates=[candidate("a")])}
    token = threading.Event()
    token.set()
    result = MultiSourceOrchestrator(adapters).run(
        MultiSourceRequest(query=query(), sources=["a"], revision=1),
        cancelled=token,
        commit=False,
    )
    only = result.sources[0]
    assert only.status == "cancelled"
    assert only.unavailable_reason == "CANCELLED"
    assert only.candidates == []
