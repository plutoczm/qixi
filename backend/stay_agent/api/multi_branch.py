"""Multi-store branch-walk and recall routes (BE2 / S12.34)."""
from __future__ import annotations

import re

from ..contracts import (
    BranchWalkBatchRequest,
    BranchWalkBatchResponse,
    BranchWalkPair,
    BranchWalkRouteRequest,
    RecallContinueRequest,
    RecallInput,
    RecallResponse,
)
from ..http_boundary import error_response


def register_multi_branch_routes(app, ctx) -> None:
    branch_walk = ctx.branch_walk
    recall = ctx.recall
    sessions = ctx.sessions
    offline_demo = ctx.offline_demo
    tuniu_source = ctx.tuniu_source

    @app.post("/api/branch-walk/batch", response_model=BranchWalkBatchResponse)
    def branch_walk_batch(request: BranchWalkBatchRequest):
        if offline_demo:
            return error_response("OFFLINE_DEMO_UNSUPPORTED",
                                  "离线演示版不包含多门店路线工作流；未调用外部来源。", 503)
        if tuniu_source:
            return error_response("SOURCE_WORKFLOW_UNAVAILABLE",
                                  "途牛多门店路线核验尚未适配，未调用旧来源。", 503)
        return branch_walk.batch(request)

    @app.post("/api/branch-walk/route", response_model=BranchWalkPair)
    def branch_walk_route(request: BranchWalkRouteRequest):
        if offline_demo:
            return error_response("OFFLINE_DEMO_UNSUPPORTED",
                                  "离线演示版不包含多门店路线工作流；未调用外部来源。", 503)
        if tuniu_source:
            return error_response("SOURCE_WORKFLOW_UNAVAILABLE",
                                  "途牛多门店路线核验尚未适配，未调用旧来源。", 503)
        return branch_walk.route(request)

    @app.post("/api/branch-walk/{operation_id}/cancel")
    def branch_walk_cancel(operation_id: str):
        if not re.fullmatch(r"[a-f0-9-]{32,36}", operation_id):
            return error_response("INVALID_INPUT", "操作编号无效。", 422)
        return branch_walk.cancel(operation_id)

    @app.post("/api/recall/continue", response_model=RecallResponse)
    def recall_continue(request: RecallContinueRequest):
        if offline_demo:
            return error_response("OFFLINE_DEMO_UNSUPPORTED",
                                  "离线演示版不包含多门店续查；未调用外部来源。", 503)
        if tuniu_source:
            return error_response("SOURCE_WORKFLOW_UNAVAILABLE",
                                  "途牛多门店续查尚未适配，未调用旧道旅。", 503)
        return recall.continuation.run(request, sessions)

    @app.post("/api/recall", response_model=RecallResponse)
    def recall_search(request: RecallInput):
        if offline_demo:
            return error_response("OFFLINE_DEMO_UNSUPPORTED",
                                  "离线演示版只包含固定候选，请使用普通查询；未调用外部来源。", 503)
        if tuniu_source:
            return error_response("SOURCE_WORKFLOW_UNAVAILABLE",
                                  "途牛多门店召回尚未适配，请先使用单城市酒店搜索。", 503)
        return recall.search(request, sessions)

    @app.post("/api/recall/{operation_id}/cancel")
    def recall_cancel(operation_id: str):
        if not re.fullmatch(r"[a-f0-9-]{32,36}", operation_id):
            return error_response("INVALID_INPUT", "操作编号无效。", 422)
        return recall.cancel(operation_id)
