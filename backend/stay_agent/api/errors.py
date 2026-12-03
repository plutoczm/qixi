"""Unified HTTP error boundary (BE2 / S12.36).

All domain exceptions map to one structured ``{"error": {...}}`` envelope with a
stable status code, so route modules only implement happy-path behaviour.
"""
from __future__ import annotations

import logging

from fastapi.exceptions import RequestValidationError

from ..branch_walk import BranchWalkError
from ..conversation_store import ConversationError
from ..generation import GenerationError
from ..http_boundary import error_response
from ..providers.llm.adapters import AdapterError
from ..recall import RecallError
from ..recall_continuation import ContinuationError
from ..storage import SessionError
from ..travel import TravelError

logger = logging.getLogger("xunqi")


def _conversation_failure(exc):
    code = exc.code
    messages = {
        "PROVIDER_DISABLED": "GPT已暂缓，当前只使用DeepSeek。",
        "REVISION_CONFLICT": "条件版本已更新，请核对最新草稿后重发。",
        "STALE_OPERATION": "该输入已被更新的条件替代，请查看最新草稿。",
        "OPERATION_CONFLICT": "操作编号与本次请求不一致，请重新发送。",
        "MODEL_BUSY": "当前理解任务较多，请稍后重试。",
        "SENSITIVE_INPUT": "请删除密钥、令牌或完整手机号后重发；住宿查询不需要这些信息。",
        "CONVERSATION_LIMIT": "本次会话达到上限，请重新开始。",
        "CONVERSATION_OPERATION_LIMIT": "本次会话达到上限，请重新开始。",
        "PENDING_INPUT_LIMIT": "未完成的修改过多，请先停止或重新开始。",
        "CONVERSATION_NOT_FOUND": "未找到会话，请重新开始。",
        "CONVERSATION_EXPIRED": "会话已过期，请重新开始。",
        "STATE_UNAVAILABLE": "本机状态库暂时无法写入，本次操作未完成；请重试。",
        "STATE_NOT_COMMITTED": "条件已变化，本次变更未写入；请刷新后重试。",
    }
    status = (
        409
        if code in (
            "REVISION_CONFLICT",
            "STALE_OPERATION",
            "OPERATION_CONFLICT",
            "STATE_NOT_COMMITTED",
        )
        else 404
        if code == "CONVERSATION_NOT_FOUND"
        else 410
        if code == "CONVERSATION_EXPIRED"
        else 429
        if code == "MODEL_BUSY"
        else 503
        if code == "STATE_UNAVAILABLE"
        else 422
    )
    return error_response(
        code, messages.get(code, "理解暂时不可用，请重新开始或使用表单。"), status
    )


def register_error_handlers(app) -> None:
    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        return error_response("INVALID_INPUT", "请检查地点、日期和入住人数。", 422)

    @app.exception_handler(Exception)
    async def unexpected_error(request, exc):
        logger.error("request_failed error_type=%s", type(exc).__name__)
        return error_response("INTERNAL_ERROR", "查询暂时不可用，请稍后重试。", 500)

    @app.exception_handler(RecallError)
    async def recall_error(request, exc):
        if exc.code in {"RECALL_ASSOCIATION_NOT_FOUND", "RECALL_ASSOCIATION_EXPIRED"}:
            return error_response(
                exc.code,
                "召回关联已过期或服务已重启，请重新召回后核对。",
                410 if exc.code.endswith("EXPIRED") else 404,
            )
        return error_response(
            exc.code,
            "多门店查询繁忙、已结束或编号重复，请重新发起。",
            409 if exc.code == "RECALL_OPERATION_CONFLICT" else 429,
        )

    @app.exception_handler(BranchWalkError)
    async def walk_error(request, exc):
        messages = {
            "WALK_CONTEXT_EXPIRED": "点位已过期，请重新批量核对。",
            "WALK_CONTEXT_NOT_FOUND": "未找到核对点位，请重新批量核对。",
            "WALK_CONTEXT_MISMATCH": "点位不属于本次召回，不能复用。",
            "WALK_IDENTITY_REQUIRED": "请分别核对并确认住宿与原召回门店。",
            "WALK_RESTAURANT_ROLE_REQUIRED": "当前门店尚未通过堂食角色门禁，不能查询堂食返程路线。",
            "WALK_OPTION_MISMATCH": "所选地点不属于这一组核对，不能交换角色。",
            "WALK_BUSY": "核对繁忙或点位名额不足，请稍后再试。",
            "CANCELLED": "本次核对已停止，请重新发起。",
            "WALK_NO_ROUTE": "本次未取得实际步行路线，不能认定达标。",
        }
        status = (
            410
            if exc.code == "WALK_CONTEXT_EXPIRED"
            else 404
            if exc.code == "WALK_CONTEXT_NOT_FOUND"
            else 429
            if exc.code == "WALK_BUSY"
            else 409
            if exc.code
            in {
                "WALK_CONTEXT_MISMATCH",
                "WALK_IDENTITY_REQUIRED",
                "WALK_RESTAURANT_ROLE_REQUIRED",
                "CANCELLED",
                "WALK_OPERATION_CONFLICT",
            }
            else 422
        )
        return error_response(
            exc.code, messages.get(exc.code, "请重新发起位置与步行核对。"), status
        )

    @app.exception_handler(ContinuationError)
    async def continuation_error(request, exc):
        messages = {
            "CONTINUATION_NOT_FOUND": "续查队列不存在或服务已重启，请重新查询。",
            "CONTINUATION_EXPIRED": "续查队列或原搜索已过期，请重新查询。",
            "CONTINUATION_STALE": "续查状态已变化；不重放旧请求，请重新查询。",
            "CONTINUATION_BUSY": "该队列正在续查或查询繁忙，请等待后再操作。",
            "CANCELLED": "已停止续查，已发出的名称不会自动重试。",
        }
        status = (
            404
            if exc.code == "CONTINUATION_NOT_FOUND"
            else 410
            if exc.code == "CONTINUATION_EXPIRED"
            else 429
            if exc.code == "CONTINUATION_BUSY"
            else 409
        )
        return error_response(
            exc.code, messages.get(exc.code, "续查未完成，请核对后再操作。"), status
        )

    @app.exception_handler(TravelError)
    async def travel_error(request, exc):
        messages = {
            "TRAVEL_CONTEXT_NOT_FOUND": "未找到地点查询，请重新检索地点。",
            "TRAVEL_CONTEXT_EXPIRED": "地点选择已过期，请重新检索地点。",
            "TRAVEL_CONTEXT_MISMATCH": "地点与本次住宿查询不一致，请重新检索。",
            "PLACE_NOT_IN_CONTEXT": "所选地点不属于本次查询，请重新检索。",
            "HOTEL_CONFIRMATION_REQUIRED": "请先核对住宿名称和地址，并确认对应同一家住宿。",
        }
        status = (
            410
            if exc.code == "TRAVEL_CONTEXT_EXPIRED"
            else 404
            if exc.code == "TRAVEL_CONTEXT_NOT_FOUND"
            else 409
            if exc.code == "TRAVEL_CONTEXT_MISMATCH"
            else 422
        )
        return error_response(exc.code, messages.get(exc.code, "请重新检索地点。"), status)

    @app.exception_handler(SessionError)
    async def session_error(request, exc):
        return error_response(
            exc.code,
            "住宿查询已失效或缺少地点身份，请重新搜索住宿。",
            404 if exc.code in ("SEARCH_NOT_FOUND", "HOTEL_NOT_IN_SEARCH") else 410,
        )

    @app.exception_handler(ConversationError)
    async def conversation_error(request, exc):
        return _conversation_failure(exc)

    @app.exception_handler(GenerationError)
    async def generation_error(request, exc):
        return _conversation_failure(exc)

    @app.exception_handler(AdapterError)
    async def adapter_error(request, exc):
        return _conversation_failure(exc)
