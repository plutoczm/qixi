"""Health / readiness route (BE2 / S12.34).

Reads only local configuration and the offline dataset manifest: it never
contacts an upstream source and never echoes a secret value.
"""
from __future__ import annotations

from ..contracts import china_today
from ..devmode import dev_unlocked, resolve_open_mode


def register_health_routes(app, ctx) -> None:
    @app.get("/api/health")
    def health():
        from ..offline_dataset import DATASET_ID, DATASET_LABEL, DATASET_VERSION
        from ..providers.data.rollinggo import ConfigurationError, load_api_key
        from ..providers.data.tuniu_mcp import TuniuConfigurationError, auth_configuration
        from ..providers.data.travel_clients import ProbeError, load_key, load_setting

        provider = ctx.provider
        dist = ctx.dist
        tuniu_source = ctx.tuniu_source
        offline_demo = ctx.offline_demo
        parallel_enabled = ctx.parallel_enabled
        root = ctx.root

        def configured(check):
            try:
                check()
                return True
            except (ProbeError, ConfigurationError, TuniuConfigurationError, OSError):
                return False

        if offline_demo:
            channels = {}
        else:
            channels = {
                "quote": {
                    "provider": "tuniu" if tuniu_source else "rollinggo",
                    "configured": provider.credential_configured(),
                    "live_verified": False,
                },
                "rollinggo": {
                    "provider": "rollinggo",
                    "configured": configured(load_api_key),
                    "live_verified": False,
                },
                "tuniu": {
                    "provider": "tuniu",
                    "configured": configured(auth_configuration),
                    "live_verified": False,
                },
                "amap": {
                    "provider": "amap",
                    "configured": configured(lambda: load_key("amap")),
                    "live_verified": False,
                },
                "tencent": {
                    "provider": "tencent",
                    "configured": configured(lambda: load_key("tencent")),
                    "live_verified": False,
                },
                "didi": {
                    "provider": "didi",
                    "configured": configured(lambda: load_key("didi")),
                    "live_verified": False,
                },
                "deepseek": {
                    "provider": "deepseek",
                    "configured": configured(lambda: load_setting("DEEPSEEK_API_KEY")),
                    "live_verified": False,
                },
            }

        return {
            "status": "ok",
            "provider": "tuniu" if tuniu_source else "rollinggo",
            "credential_configured": provider.credential_configured(),
            "web_ready": (dist / "index.html").is_file(),
            "today_shanghai": china_today().isoformat(),
            "features": {"maps": True, "fare": True, "llm": True,
                         "multi_branch_recall": not tuniu_source,
                         "developer_mode": resolve_open_mode(root) == "developer",
                         "dev_unlock": dev_unlocked(),
                         **({"parallel_search": True} if parallel_enabled else {})},
            "data_mode": "offline" if offline_demo else "live",
            "dataset": None if not offline_demo else {
                "id": DATASET_ID,
                "label": DATASET_LABEL,
                "version": DATASET_VERSION,
                "synthetic": True,
            },
            "channels": channels,
        }
