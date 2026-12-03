"""Search, quote and candidate-discovery routes (BE2 / S12.34).

Everything is injected via ``ctx``; the handlers only branch on mode and map
domain failures to structured errors.
"""
from __future__ import annotations

from pydantic import ValidationError

from ..contracts import (
    DiscoveryResponse,
    QuotesResponse,
    QuoteRequest,
    SearchInput,
    SearchPageRequest,
    SearchResponse,
)
from ..decision import build_quote_decision
from ..discovery_service import DiscoveryError
from ..http_boundary import error_response
from ..parallel_search import ParallelSearchRequest, ParallelSearchResponse
from ..providers.data.tuniu import TuniuFailure
from ..storage import SessionError


def register_search_routes(app, ctx) -> None:
    provider = ctx.provider
    sessions = ctx.sessions
    parallel = ctx.parallel
    tuniu = ctx.tuniu
    tuniu_source = ctx.tuniu_source
    parallel_enabled = ctx.parallel_enabled
    offline_demo = ctx.offline_demo
    discovery = ctx.discovery

    @app.post("/api/search", response_model=SearchResponse)
    def search(query: SearchInput):
        return provider.search(query, sessions)

    @app.post("/api/search/parallel", response_model=ParallelSearchResponse)
    def search_parallel(request: ParallelSearchRequest):
        if parallel is None:
            return error_response("SOURCE_WORKFLOW_UNAVAILABLE", "当前模式未启用三家并行查询。", 503)
        try:
            return parallel.search(request, sessions)
        except SessionError as error:
            return error_response(error.code, "并行查询已存在或当前繁忙。", 409)

    @app.post("/api/search/parallel/{operation_id}/cancel")
    def cancel_parallel_search(operation_id: str):
        if parallel is None:
            return error_response("SOURCE_WORKFLOW_UNAVAILABLE", "当前模式未启用三家并行查询。", 503)
        if not 32 <= len(operation_id) <= 36 or any(c not in "0123456789abcdef-" for c in operation_id):
            return error_response("INVALID_OPERATION_ID", "查询编号无效。", 422)
        try:
            parallel.cancel(operation_id)
        except SessionError as error:
            return error_response(error.code, "当前查询繁忙。", 409)
        return {"accepted": True}

    @app.post("/api/discovery", response_model=DiscoveryResponse)
    def discovery_search(query: SearchInput):
        """Candidate discovery only: one bounded call, no quote, no merge."""
        if offline_demo:
            return discovery.search(query)
        try:
            return discovery.search(query)
        except DiscoveryError as error:
            return error_response(
                error.code,
                "飞猪候选只支持按城市查询；请把地点类型改为城市。",
                422,
            )

    @app.post("/api/search/next", response_model=SearchResponse)
    def search_next(request: SearchPageRequest):
        if offline_demo:
            return error_response("OFFLINE_DEMO_UNSUPPORTED",
                                  "离线演示数据集没有分页；未调用外部来源。", 503)
        if not (tuniu_source or parallel_enabled):
            return error_response("SOURCE_WORKFLOW_UNAVAILABLE",
                                  "当前来源不支持此途牛专用分页。", 503)
        try:
            sessions.ensure_live(request.request_id)
            return tuniu.next_page(request.request_id, request.expected_page, sessions)
        except SessionError:
            return error_response("SEARCH_EXPIRED", tuniu.error("SEARCH_EXPIRED").message, 409)
        except TuniuFailure as failure:
            status = 429 if failure.code in ("RATE_LIMITED", "REQUEST_LIMIT") else 409
            return error_response(failure.code, tuniu.error(failure.code).message, status)

    @app.post("/api/hotels/{hotel_id}/quotes", response_model=QuotesResponse)
    def quotes(hotel_id: int, query: QuoteRequest):
        if not 0 < hotel_id < 2**31:
            return error_response("INVALID_HOTEL_ID", "住宿编号无效，请重新搜索。", 422)
        try:
            context = sessions.load(query.request_id, hotel_id, include_source=True)
        except SessionError as error:
            messages = {
                "SEARCH_NOT_FOUND": "未找到这次搜索，请重新查询。",
                "SEARCH_EXPIRED": "这次搜索已过期，请重新查询。",
                "HOTEL_NOT_IN_SEARCH": "该住宿不属于这次搜索，请重新查询。",
            }
            return error_response(
                error.code,
                messages.get(error.code, "请重新搜索。"),
                410 if error.code == "SEARCH_EXPIRED" else 404,
            )
        try:
            source = context.pop("_supplier_source", None)
            original_query = SearchInput.model_validate(context)
        except ValidationError:
            return error_response("SEARCH_EXPIRED", "搜索日期已失效，请重新查询。", 410)
        quote_provider = parallel.services.get(source, provider) if parallel is not None else provider
        result = quote_provider.quotes(query.request_id, hotel_id, original_query)
        result.decision = build_quote_decision(result)
        return result
