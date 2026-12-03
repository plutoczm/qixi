"""Offline checkpoint routes (BE2 / S12.34).

Only registered for the offline demo app; persisted under the app's runtime root.
"""
from __future__ import annotations

from ..http_boundary import error_response


def register_checkpoint_routes(app, ctx) -> None:
    from ..checkpoint import (
        CheckpointError,
        create_checkpoint,
        health_payload,
        inspect_checkpoint,
    )
    from fastapi.responses import JSONResponse
    import datetime as _datetime
    from pathlib import Path as _Path

    root = ctx.root
    provider = ctx.provider
    conversation = ctx.conversation

    def _latest_checkpoint():
        directory = _Path(getattr(app.state, "runtime_root", None) or root / "runtime") / "checkpoints"
        if not directory.is_dir():
            return None
        try:
            candidates = sorted(
                (path for path in directory.iterdir()
                 if path.is_dir() and (path / "checkpoint.json").is_file()),
                key=lambda path: path.stat().st_mtime,
                reverse=True,
            )
            return candidates[0].name if candidates else None
        except OSError:
            return None

    def _checkpoint_state():
        label = _latest_checkpoint()
        if label is None:
            return health_payload(True)
        try:
            return health_payload(True, inspect_checkpoint(
                root, label, allow_commit_mismatch=True,
                runtime_root=getattr(app.state, "runtime_root", None),
            ))
        except CheckpointError:
            return health_payload(True)

    def checkpoint_status():
        return _checkpoint_state()

    def save_checkpoint():
        label = "break-" + _datetime.datetime.now(
            _datetime.timezone.utc
        ).strftime("%Y%m%dT%H%M%S%fZ")
        try:
            path = create_checkpoint(
                root, label, runtime_root=getattr(app.state, "runtime_root", None),
            )
        except CheckpointError as error:
            return JSONResponse(
                {"error": {"code": str(error), "message": "断点保存失败，现有数据保持不变。"}},
                status_code=503,
            )
        return {"status": "saved", "checkpoint": health_payload(False,
                inspect_checkpoint(root, path.name, allow_commit_mismatch=True,
                                   runtime_root=getattr(app.state, "runtime_root", None)))}

    def resume_checkpoint():
        label = _latest_checkpoint()
        if label is None:
            return {
                "status": "unavailable",
                "checkpoint_id": None,
                "saved_at": None,
                "disconnected_at": None,
                "search": None,
                "conversation": None,
                "warnings": ["没有找到可恢复的断点记录。"],
                "error": {"code": "CHECKPOINT_NOT_FOUND", "message": "请先保存断点。"},
            }
        from ..offline_app import build_checkpoint_resume

        return build_checkpoint_resume(
            provider, conversation, root, label,
            runtime_root=getattr(app.state, "runtime_root", None),
        )

    app.add_api_route("/api/checkpoint", checkpoint_status, methods=["GET"])
    app.add_api_route("/api/checkpoint", save_checkpoint, methods=["POST"])
    app.add_api_route("/api/checkpoint/resume", resume_checkpoint, methods=["GET"])
