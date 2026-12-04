"""Developer endpoints.

The settings endpoints are always reachable for a live app so the open mode can
be switched from the UI. The developer tools themselves answer only while the
resolved open mode is ``developer``; otherwise they return 404 so the user path
stays clean.
"""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict

from ..http_boundary import error_response
from . import (
    OPEN_MODES,
    dev_unlocked,
    load_open_mode,
    resolve_open_mode,
    save_open_mode,
)
from . import trace as dev_trace
from . import workflow as dev_workflow
from . import evaluation as dev_evaluation
from . import eval_report as dev_eval_report
from . import eval_reports as dev_eval_reports
from . import policy as dev_policy
from . import reliability as dev_reliability


class OpenModeUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    open_mode: str


class PolicyUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    retry: dict | None = None
    idempotency: dict | None = None
    degradation: dict | None = None


def build_dev_router(root: Path) -> APIRouter:
    root = Path(root)
    router = APIRouter(prefix="/api/dev", tags=["dev"])

    def in_developer() -> bool:
        return resolve_open_mode(root) == "developer"

    def disabled():
        return error_response("DEV_DISABLED", "开发者模式未开启。", 404)

    @router.get("/health")
    def dev_health():
        if not in_developer():
            return disabled()
        return {
            "status": "ok",
            "mode": "developer",
            "unlocked": True,
            "tool_gate": "developer-only",
            "settings_gate": "always",
            "capabilities": {
                "workflow": True,
                "trace": True,
                "evaluation": True,
                "idempotency": True,
                "dsl": True,
            },
        }

    @router.get("/settings")
    def get_settings():
        return {
            "open_mode": load_open_mode(root),
            "developer": in_developer(),
            "unlocked": dev_unlocked(),
            "modes": list(OPEN_MODES),
        }

    @router.post("/settings")
    def set_settings(update: OpenModeUpdate):
        if update.open_mode not in OPEN_MODES:
            return error_response("INVALID_OPEN_MODE", "打开方式无效。", 422)
        save_open_mode(root, update.open_mode)
        return {"open_mode": update.open_mode, "developer": update.open_mode == "developer"}

    @router.get("/workflow")
    def get_workflow():
        if not in_developer():
            return disabled()
        return dev_workflow.workflow_payload()

    @router.get("/metrics")
    def get_metrics():
        if not in_developer():
            return disabled()
        return dev_evaluation.evaluate(policy=dev_policy.load_effective(root))

    @router.get("/reliability")
    def get_reliability():
        if not in_developer():
            return disabled()
        return {
            "policy": dev_policy.load_effective(root),
            "policy_scope": "evaluation/drill only; not applied to the production request path",
            "capabilities": {
                "idempotency": True,
                "retry": True,
                "compensation": True,
            },
        }

    @router.get("/policy")
    def get_policy():
        if not in_developer():
            return disabled()
        return dev_policy.describe(root)

    @router.put("/policy")
    def put_policy(update: PolicyUpdate):
        if not in_developer():
            return disabled()
        patch = {group: value for group, value in update.model_dump().items() if value is not None}
        try:
            dev_policy.save_override(root, patch)
        except ValueError as error:
            return error_response(
                "POLICY_INVALID", "策略参数不合法：%s" % error, 422
            )
        return dev_policy.describe(root)

    @router.post("/policy/reset")
    def reset_policy():
        if not in_developer():
            return disabled()
        dev_policy.reset_override(root)
        return dev_policy.describe(root)

    @router.get("/evaluations")
    def list_evaluations():
        if not in_developer():
            return disabled()
        return dev_eval_reports.list_reports(root)

    @router.get("/evaluations/compare")
    def compare_evaluations(a: str, b: str):
        if not in_developer():
            return disabled()
        try:
            return dev_eval_reports.compare(root, a, b)
        except dev_eval_reports.ReportError as error:
            return error_response(error.code, error.message, error.status)
        except dev_eval_report.IncomparableError as error:
            return error_response("INCOMPARABLE", "两份报告不可比：%s" % error, 422)

    @router.get("/evaluations/{report_id}")
    def get_evaluation(report_id: str):
        if not in_developer():
            return disabled()
        try:
            return dev_eval_reports.load_report(root, report_id)
        except dev_eval_reports.ReportError as error:
            return error_response(error.code, error.message, error.status)

    @router.get("/evaluations/{report_id}/export")
    def export_evaluation(report_id: str, format: str = "json"):
        if not in_developer():
            return disabled()
        try:
            payload = dev_eval_reports.load_report(root, report_id)
        except dev_eval_reports.ReportError as error:
            return error_response(error.code, error.message, error.status)
        if format not in ("json", "csv"):
            return error_response("INVALID_FORMAT", "导出格式仅支持 json 或 csv。", 422)
        if format == "csv":
            body = dev_eval_reports.export_csv(report_id, payload)
            return Response(
                content=body,
                media_type="text/csv; charset=utf-8",
                headers={"Content-Disposition": "attachment; filename=%s.csv" % report_id},
            )
        body = json.dumps(payload, ensure_ascii=False, indent=2)
        return Response(
            content=body,
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=%s.json" % report_id},
        )

    @router.get("/traces")
    def list_traces():
        if not in_developer():
            return disabled()
        recorder = dev_trace.get_recorder()
        return {"runs": recorder.run_summaries()}

    @router.get("/traces/{run_id}")
    def get_trace(run_id: str):
        if not in_developer():
            return disabled()
        events = dev_trace.get_recorder().events(run_id)
        if not events:
            return error_response("TRACE_NOT_FOUND", "未找到该运行记录。", 404)
        return {"run_id": run_id, "events": events}

    return router
