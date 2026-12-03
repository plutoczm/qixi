"""Typed configuration and application-context assembly (BE2 / S12.34-S12.35).

The composition root lives here so ``main.create_app`` stays a thin assembler:
environment + runtime-directory validation, a typed :class:`AppConfig`, and the
injectable :class:`AppContext` that owns every long-lived service and its
lifecycle.  Importing this module performs no network I/O and never touches the
personal runtime: every default store resolves beneath an explicitly supplied
runtime root, and the default root is the repository root only for production
entry points.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
import logging
import os

from .branch_walk import BranchWalkService
from .conversation import ConversationService
from .conversation_store import ConversationStore
from .discovery_service import DiscoveryService
from .parallel_search import ParallelSearch
from .poi_nearby import NearbyPlaceService
from .recall import RecallService
from .service import QuoteService
from .storage import SessionStore
from .travel import TravelService
from .tuniu_service import TuniuQuoteService
from .devmode import resolve_open_mode
from .devmode import trace as dev_trace
from .runtime_paths import resolve_runtime_root

DEFAULT_ROOT = Path(__file__).resolve().parents[2]
logger = logging.getLogger("xunqi")

VALID_DATA_MODES = ("offline", "live")
VALID_HOTEL_SOURCES = ("tuniu", "rollinggo")


class ConfigurationError(ValueError):
    """Raised before startup when an environment value cannot build the app."""


@dataclass(frozen=True)
class AppConfig:
    """Typed, validated runtime configuration resolved from the environment."""

    data_mode: str
    hotel_source: str
    runtime_dir: Path | None
    web_root: Path | None = None

    @classmethod
    def from_env(cls) -> "AppConfig":
        data_mode = os.environ.get("XUNQI_DATA_MODE", "live").strip()
        if data_mode not in VALID_DATA_MODES:
            raise ConfigurationError("INVALID_DATA_MODE")
        hotel_source = os.environ.get("XUNQI_HOTEL_SOURCE", "rollinggo").strip()
        runtime = os.environ.get("XUNQI_RUNTIME_DIR")
        return cls(
            data_mode=data_mode,
            hotel_source=hotel_source,
            runtime_dir=Path(runtime) if runtime else None,
        )

    def validate_source(self) -> None:
        """Validate the hotel source only when a built-in provider must be chosen."""
        if self.hotel_source not in VALID_HOTEL_SOURCES:
            raise ConfigurationError("INVALID_HOTEL_SOURCE")


@dataclass
class AppContext:
    """Everything ``create_app`` needs, injected rather than imported ad hoc."""

    root: Path
    config: AppConfig
    runtime_root: Path
    dist: Path
    offline_demo: bool
    dev_capable: bool
    tuniu_source: bool
    parallel_enabled: bool
    provider: object
    rollinggo: object
    tuniu: object
    sessions: object
    conversation: object
    recall: object
    discovery: object
    branch_walk: object
    travel: object | None
    nearby: object
    parallel: object | None

    @asynccontextmanager
    async def lifespan(self, app):
        self.conversation.recover()
        yield
        self.branch_walk.close()
        self.recall.close()
        self.conversation.close()
        if self.parallel is not None:
            self.parallel.close()


def build_app_context(
    *,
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
    config: AppConfig | None = None,
    root: Path | None = None,
) -> AppContext:
    """Assemble the injectable context exactly as the legacy ``create_app`` did.

    The offline short-circuit (``build_offline_app``) stays in ``main.create_app``
    because it constructs a different synthetic provider set; this factory only
    runs for the live/synthetic-service paths.
    """
    config = config or AppConfig.from_env()
    root = Path(root) if root is not None else DEFAULT_ROOT
    # S12.36: one resolver for the whole runtime tree (database, settings,
    # developer policy, quota ledger, checkpoints, single-instance lock).
    runtime_root = resolve_runtime_root(root)

    if service is not None:
        provider = service
    else:
        config.validate_source()
        provider = TuniuQuoteService() if config.hotel_source == "tuniu" else QuoteService()
    tuniu_source = isinstance(provider, TuniuQuoteService)
    offline_demo = offline_demo or (service is not None and config.data_mode == "offline")
    parallel_enabled = not offline_demo and (service is None or parallel_service is not None)
    dev_capable = not offline_demo
    # Trace recording is a developer diagnostic: it must stop adding records the
    # moment the app is in user mode, and switching the mode must take effect
    # without a restart. ``mode_check`` is evaluated per event, so a downgrade to
    # user mode from the settings endpoint silences the recorder immediately.
    dev_trace.set_recorder(
        dev_trace.TraceRecorder(mode_check=lambda: resolve_open_mode(root) == "developer")
        if dev_capable
        else dev_trace.NullRecorder()
    )
    rollinggo = QuoteService() if tuniu_source else provider
    tuniu = provider if tuniu_source else TuniuQuoteService()
    parallel = (parallel_service or ParallelSearch(rollinggo, tuniu)) if parallel_enabled else None
    sessions = (
        session_store
        if session_store is not None
        else SessionStore(runtime_root / "search.sqlite3")
    )
    dist = Path(web_root) if web_root is not None else root / "frontend/dist"
    conversation = (
        conversation_service
        if conversation_service is not None
        else ConversationService(store=ConversationStore(runtime_root / "conversations.sqlite3"))
    )
    recall = recall_service if recall_service is not None else RecallService(quote_service=provider)
    discovery = discovery_service if discovery_service is not None else DiscoveryService()
    branch_walk = (
        branch_walk_service
        if branch_walk_service is not None
        else BranchWalkService(recall, sessions)
    )
    travel = (
        travel_service
        if travel_service is not None
        else None if offline_demo else TravelService()
    )
    nearby = nearby_service if nearby_service is not None else NearbyPlaceService(
        supplier_source="tuniu" if tuniu_source else "rollinggo",
    )
    if getattr(nearby, "city_observations", None) is None:
        nearby.city_observations = getattr(rollinggo, "city_observations", None)
    return AppContext(
        root=root,
        config=config,
        runtime_root=runtime_root,
        dist=dist,
        offline_demo=offline_demo,
        dev_capable=dev_capable,
        tuniu_source=tuniu_source,
        parallel_enabled=parallel_enabled,
        provider=provider,
        rollinggo=rollinggo,
        tuniu=tuniu,
        sessions=sessions,
        conversation=conversation,
        recall=recall,
        discovery=discovery,
        branch_walk=branch_walk,
        travel=travel,
        nearby=nearby,
        parallel=parallel,
    )
