"""Conversation and model-selection routes (BE2 / S12.34)."""
from __future__ import annotations

from ..contracts import CancelInterpretRequest, ConversationState, InterpretRequest
from ..providers.data.travel_clients import ProbeError, load_setting


def register_conversation_routes(app, ctx) -> None:
    conversation = ctx.conversation
    offline_demo = ctx.offline_demo

    @app.get("/api/models")
    def models():
        if offline_demo:
            return {
                "default_provider": "local",
                "providers": [
                    {"id": "deepseek", "name": "本地规则解析（离线演示）",
                     "enabled": True, "configured": True},
                    {"id": "pi_chatgpt", "name": "GPT（暂缓）", "enabled": False,
                     "configured": False},
                ],
            }
        try:
            configured = bool(load_setting("DEEPSEEK_API_KEY", required=False))
        except ProbeError:
            configured = False
        return {
            "default_provider": "deepseek",
            "providers": [
                {
                    "id": "deepseek",
                    "name": "DeepSeek V4.1 Flash",
                    "enabled": True,
                    "configured": configured,
                },
                {"id": "pi_chatgpt", "name": "GPT（暂缓）", "enabled": False, "configured": False},
            ],
        }

    @app.post("/api/conversations", response_model=ConversationState)
    def create_conversation():
        return conversation.create()

    @app.get("/api/conversations/{conversation_id}", response_model=ConversationState)
    def get_conversation(conversation_id: str):
        return conversation.view(conversation_id)

    @app.post("/api/conversations/{conversation_id}/operations", response_model=ConversationState)
    def interpret(conversation_id: str, request: InterpretRequest):
        return conversation.start(conversation_id, request)

    @app.post("/api/conversations/{conversation_id}/cancel", response_model=ConversationState)
    def cancel_interpret(conversation_id: str, request: CancelInterpretRequest):
        return conversation.cancel(conversation_id, request)
