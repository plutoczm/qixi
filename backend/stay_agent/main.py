"""Loopback-only FastAPI application for the approved quote-browser scope.

This module is the assembler only. Route groups live in :mod:`stay_agent.api.*`
and receive every dependency through the injected
:class:`stay_agent.app_context.AppContext`; configuration, runtime-directory and
lifecycle live in :mod:`stay_agent.app_context`.  Importing this module is inert
while ``XUNQI_SKIP_DEFAULT_APP=1`` so tests never build a live app or touch the
personal runtime store.
"""

from pathlib import Path
import os

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .app_context import AppConfig, build_app_context
from .api.checkpoint import register_checkpoint_routes
from .api.conversation import register_conversation_routes
from .api.errors import register_error_handlers
from .api.health import register_health_routes
from .api.multi_branch import register_multi_branch_routes
from .api.search import register_search_routes
from .api.travel import register_travel_routes
from .http_boundary import LocalRequestGuard, error_response

ROOT = Path(__file__).resolve().parents[2]


def create_app(
    service=None,
    session_store=None,
    web_root=None,
    travel_service=None,
    conversation_service=None,
    recall_service=None,
    branch_walk_service=None,
    discovery_service=None,
    offline_demo=False,
    nearby_service=None,
    parallel_service=None,
):
    config = AppConfig.from_env()
    if service is None and config.data_mode == "offline":
        from .offline_app import build_offline_app

        return build_offline_app(web_root=web_root, runtime_root=config.runtime_dir)

    ctx = build_app_context(
        service=service,
        session_store=session_store,
        web_root=web_root,
        travel_service=travel_service,
        conversation_service=conversation_service,
        recall_service=recall_service,
        branch_walk_service=branch_walk_service,
        discovery_service=discovery_service,
        offline_demo=offline_demo,
        nearby_service=nearby_service,
        parallel_service=parallel_service,
        config=config,
        root=ROOT,
    )

    app = FastAPI(
        title="寻栖房价查询", version="0.9.0", docs_url=None, redoc_url=None, lifespan=ctx.lifespan
    )

    app.state.conversation = ctx.conversation
    app.state.service = ctx.provider
    app.state.sessions = ctx.sessions
    app.state.travel = ctx.travel
    app.state.nearby = ctx.nearby
    app.add_middleware(LocalRequestGuard)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    register_error_handlers(app)
    register_health_routes(app, ctx)
    register_multi_branch_routes(app, ctx)
    register_travel_routes(app, ctx)
    register_search_routes(app, ctx)
    register_conversation_routes(app, ctx)
    if ctx.offline_demo:
        register_checkpoint_routes(app, ctx)

    if ctx.dev_capable:
        from .devmode.routes import build_dev_router

        app.include_router(build_dev_router(ROOT))

    # Reserved API paths never fall through to an HTML page.
    @app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
    def unknown_api(path: str):
        return error_response("NOT_FOUND", "接口不存在。", 404)

    if (ctx.dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=str(ctx.dist), html=True), name="web")
    return app


# The offline test harness imports this module only to reach ``create_app``.
# Building the live application at import time would create the personal runtime
# SQLite store as an undocumented side effect, so import stays inert when
# XUNQI_SKIP_DEFAULT_APP=1 (set by the root conftest.py and by BE1 isolation).
if os.environ.get("XUNQI_SKIP_DEFAULT_APP") == "1":
    app = None
else:
    app = create_app()
