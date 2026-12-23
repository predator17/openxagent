"""Async campaign orchestration facade coordinating storage, streaming, X auth, and LangGraph."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from contextlib import suppress
import hmac
import importlib
import inspect
import math
import os
from pathlib import Path
import platform
from typing import TYPE_CHECKING, cast
from uuid import uuid4

from langgraph.types import Command
import structlog

from openxagent.models.activity import ActivityEvent, ActivityKind, activity_scope
from openxagent.models.errors import BudgetExceededError
from openxagent.settings import (
    get_settings,
    resolve_data_path,
    resolve_x_bearer_token,
)
from openxagent.tools.notifications import generate_hmac_token, verify_hmac_token
from openxagent.tools.publishing.x_oauth import (
    XOAuth2TokenRecord,
    XOAuthConfigurationError as XOAuthConfigurationError,  # noqa: PLC0414
    XTokenStore,
    has_x_write_credentials,
    resolve_x_token_store_path,
)
from openxagent.web.errors import (
    CampaignBudgetError as CampaignBudgetError,  # noqa: PLC0414
    CampaignConflictError as CampaignConflictError,  # noqa: PLC0414
    CampaignNotFoundError as CampaignNotFoundError,  # noqa: PLC0414
    CampaignValidationError as CampaignValidationError,  # noqa: PLC0414
    CompiledGraphProtocol as CompiledGraphProtocol,  # noqa: PLC0414
    EnvStatusFn as EnvStatusFn,  # noqa: PLC0414
    GraphFactory as GraphFactory,  # noqa: PLC0414
    HmacVerificationError as HmacVerificationError,  # noqa: PLC0414
    MediaGenerationError as MediaGenerationError,  # noqa: PLC0414
    MediaGeneratorFn as MediaGeneratorFn,  # noqa: PLC0414
    ModelCatalogProtocol as ModelCatalogProtocol,  # noqa: PLC0414
    PolishFn as PolishFn,  # noqa: PLC0414
    PublishExecutionError as PublishExecutionError,  # noqa: PLC0414
    SafetyEvaluatorFn as SafetyEvaluatorFn,  # noqa: PLC0414
    XPublishFn as XPublishFn,  # noqa: PLC0414
)
from openxagent.web.graph_wiring import (
    build_default_cost_tracker as _build_default_cost_tracker,
    build_llm_gateway,
    build_studio_graph,
    build_supervisor,
    build_x_search_tool,
    check_tracker_budget as _check_tracker_budget,
    default_env_status as _default_env_status,
    instantiate_media_adapter,
    run_default_generate_image,
    run_default_generate_video,
    run_default_on_demand_safety,
    run_default_polish,
    run_default_publish_x,
    unpack_env_status as _unpack_env_status,
)
from openxagent.web.projections import (
    _DEFAULT_IMAGE_ESTIMATE_USD,
    _DEFAULT_POLISH_ESTIMATE_USD,
    _IMAGE_RESOLUTION_ESTIMATE_USD,
    _as_float as _as_float,  # noqa: PLC0414
    _as_int as _as_int,  # noqa: PLC0414
    _build_human_decision,
    _build_topic_decision_payload,
    _coerce_catalog_item as _coerce_catalog_item,  # noqa: PLC0414
    _coerce_catalog_response as _coerce_catalog_response,  # noqa: PLC0414
    _curated_fallback_catalog as _curated_fallback_catalog,  # noqa: PLC0414
    _estimate_video_usd,
    _extract_hashtags,
    _fail_closed_safety_detail,
    _parse_critic as _parse_critic,  # noqa: PLC0414
    _parse_media_assets as _parse_media_assets,  # noqa: PLC0414
    _parse_publish_receipt as _parse_publish_receipt,  # noqa: PLC0414
    _parse_safety as _parse_safety,  # noqa: PLC0414
    _parse_scout_signals as _parse_scout_signals,  # noqa: PLC0414
    _parse_topic_item as _parse_topic_item,  # noqa: PLC0414
    _render_thread_markdown as _render_thread_markdown,  # noqa: PLC0414
    _safety_allows_publish,
    _safety_explicitly_failed,
    _to_plain_dict,
    append_draft_history,
    apply_graph_delta,
    build_initial_graph_state,
    extract_snapshot_interrupts,
    extract_snapshot_next_nodes,
    media_config_from_campaign,
    project_content_delta,
    project_discovery_delta,
    project_review_delta,
    summarize_campaign,
    sync_media_attachments_to_thread,
)
from openxagent.web.schemas import (
    DEFAULT_BUDGET_CAP_USD,
    DEFAULT_GROK_X_SEARCH_MODEL,
    DEFAULT_IMAGE_MODEL,
    DEFAULT_PROVIDER,
    DEFAULT_REASONING_MODEL,
    DEFAULT_THINKING_LEVEL,
    DEFAULT_VIDEO_MODEL,
    RESUMABLE_STATUSES,
    THINKING_LEVELS,
    X_POST_CHAR_LIMIT,
    BudgetCallItem,
    BudgetResponse,
    CampaignConfig,
    CampaignCostDetail,
    CampaignDetail,
    CampaignListResponse,
    CampaignStatus,
    CreateCampaignRequest,
    CreateCampaignResponse,
    DeleteCampaignResponse,
    EventType,
    HealthResponse,
    HmacDecisionResponse,
    InterruptDetail,
    InterruptKind,
    MediaAssetItem,
    ModelsInfo,
    PatchThreadRequest,
    PipelineEventItem,
    PolishRequest,
    ProviderModelsResponse,
    ProviderName,
    ProvidersStatusInfo,
    ProviderStatusInfo,
    PublishCampaignRequest,
    PublishReceiptItem,
    RegenerateMediaRequest,
    RegenerateMediaResponse,
    ResumeCampaignRequest,
    ReviewRequest,
    SafetyDetail,
    SelectTopicRequest,
    StreamFrame,
    ThinkingLevel,
    TopicAlternativeItem,
    XAuthHost,
    XConnectionStatusResponse,
    XOAuthDisconnectResponse,
    XOAuthStartResponse,
    XSaveCredentialsRequest,
    XSearchBackendStatus,
    XThreadDetail,
    XVerifyResponse,
    default_models_for_provider,
    utc_now_iso,
)
from openxagent.web.store import CampaignStore
from openxagent.web.stream_hub import (
    _MAX_ACTIVITY_LOG_ITEMS as _MAX_ACTIVITY_LOG_ITEMS,  # noqa: PLC0414
    _MAX_LIVE_THINKING_CHARS as _MAX_LIVE_THINKING_CHARS,  # noqa: PLC0414
    _MAX_STORED_EVENTS as _MAX_STORED_EVENTS,  # noqa: PLC0414
    CampaignStreamHub,
)
from openxagent.web.x_service import XAccountService

if TYPE_CHECKING:
    import httpx

    from openxagent.llm.gateway import LLMGateway
    from openxagent.models.user import HumanCheckpointDecision
    from openxagent.observability.cost import CostTracker
    from openxagent.tools.registry import ToolRegistry

logger = structlog.get_logger(__name__)

_DEFAULT_CAMPAIGNS_DB_PATH = Path("data/campaigns.sqlite")
_DEFAULT_CHECKPOINTS_DB_PATH = Path("data/checkpoints.sqlite")
_DEFAULT_COST_LEDGER_DB_PATH = Path("data/cost_ledger.sqlite")
_DEFAULT_DRAFTS_DIR = Path("data/drafts")

_COST_EPSILON = 1e-9
_ON_DEMAND_SAFETY_ALLOWANCE_USD = 0.15
_REVIEWABLE_STATUSES: frozenset[str] = (
    frozenset({"awaiting_review", "approved"}) | RESUMABLE_STATUSES
)


def _resolve_health_models(
    settings: object | None,
    default_provider: ProviderName,
) -> ModelsInfo:
    """Resolve active reasoning/image/video model slugs from ``Settings`` and provider."""
    def_reasoning, def_image, def_video = default_models_for_provider(default_provider)
    if settings is None:
        return ModelsInfo(reasoning=def_reasoning, image=def_image, video=def_video)

    raw_r = str(getattr(settings, "reasoning_model", "") or "").strip()
    raw_i = str(getattr(settings, "image_model", "") or "").strip()
    raw_v = str(getattr(settings, "video_model", "") or "").strip()

    if default_provider == "gemini":
        reasoning = def_reasoning if (not raw_r or raw_r == DEFAULT_REASONING_MODEL) else raw_r
        image = def_image if (not raw_i or raw_i == DEFAULT_IMAGE_MODEL) else raw_i
        video = def_video if (not raw_v or raw_v == DEFAULT_VIDEO_MODEL) else raw_v
    else:
        reasoning = raw_r or def_reasoning
        image = raw_i or def_image
        video = raw_v or def_video

    return ModelsInfo(reasoning=reasoning, image=image, video=video)


def _resolve_x_token_store(
    *,
    campaigns_db_path: str,
    x_token_store: XTokenStore | None,
    x_token_store_path: Path | str | None,
) -> XTokenStore:
    """Resolve ``XTokenStore`` respecting explicit DI, env overrides, and test isolation."""
    if x_token_store is not None:
        return x_token_store
    if x_token_store_path is not None:
        return XTokenStore(x_token_store_path)
    if (
        os.getenv("OPENXAGENT_X_TOKEN_STORE_PATH") or os.getenv("PRED17_X_TOKEN_STORE_PATH") or ""
    ).strip():
        return XTokenStore(resolve_x_token_store_path())
    if campaigns_db_path == ":memory:":
        return XTokenStore(":memory:")
    if Path(campaigns_db_path) != _DEFAULT_CAMPAIGNS_DB_PATH:
        return XTokenStore(Path(campaigns_db_path).parent / "x_tokens.sqlite")
    return XTokenStore(resolve_x_token_store_path())


def _resolve_chroma_path(
    *,
    campaigns_db_path: str,
    chroma_path: Path | str | None,
) -> Path | None:
    """Resolve persistent Chroma directory (``None`` for ``:memory:``)."""
    if chroma_path is not None:
        raw = str(chroma_path).strip()
        return None if not raw or raw == ":memory:" else Path(raw)
    if campaigns_db_path == ":memory:":
        return None
    if Path(campaigns_db_path) != _DEFAULT_CAMPAIGNS_DB_PATH:
        return Path(campaigns_db_path).parent / "chroma"
    with suppress(Exception):
        return resolve_data_path(get_settings().chroma_path, "chroma_data")
    return Path("data/chroma")


class CampaignManager:
    """Orchestrates async LangGraph campaigns, SQLite persistence, cost tracking, and WS streams.

    Thin facade delegating persistence to :class:`CampaignStore`, WebSocket pub/sub to
    :class:`CampaignStreamHub`, X OAuth to :class:`XAccountService`, and production
    pipeline wiring to ``web.graph_wiring``. All external backends remain injectable
    for deterministic offline testing.
    """

    def __init__(
        self,
        *,
        campaigns_db_path: Path | str = _DEFAULT_CAMPAIGNS_DB_PATH,
        checkpoints_db_path: Path | str = _DEFAULT_CHECKPOINTS_DB_PATH,
        cost_ledger_db_path: Path | str | None = _DEFAULT_COST_LEDGER_DB_PATH,
        drafts_dir: Path | str = _DEFAULT_DRAFTS_DIR,
        chroma_path: Path | str | None = None,
        global_budget_cap_usd: float = DEFAULT_BUDGET_CAP_USD,
        cost_tracker: CostTracker | None = None,
        graph_factory: GraphFactory | None = None,
        polish_fn: PolishFn | None = None,
        image_generator: MediaGeneratorFn | None = None,
        video_generator: MediaGeneratorFn | None = None,
        x_publish_fn: XPublishFn | None = None,
        safety_evaluator: SafetyEvaluatorFn | None = None,
        hmac_generator: Callable[..., str] | None = None,
        hmac_verifier: Callable[..., bool] | None = None,
        env_status_fn: EnvStatusFn | None = None,
        catalog_service: ModelCatalogProtocol | None = None,
        x_token_store_path: Path | str | None = None,
        x_token_store: XTokenStore | None = None,
        x_http_client: httpx.AsyncClient | None = None,
    ) -> None:
        """Initialise the manager without performing disk I/O until ``startup()``."""
        self._campaigns_db_path = str(campaigns_db_path)
        self._checkpoints_db_path = str(checkpoints_db_path)
        self._cost_ledger_db_path = (
            Path(cost_ledger_db_path) if cost_ledger_db_path is not None else None
        )
        self.drafts_dir = Path(drafts_dir)
        self._chroma_path = _resolve_chroma_path(
            campaigns_db_path=self._campaigns_db_path,
            chroma_path=chroma_path,
        )
        self._global_budget_cap_usd = global_budget_cap_usd

        self._injected_cost_tracker = cost_tracker
        self._cost_tracker: CostTracker | None = cost_tracker
        self._graph_factory = graph_factory
        self._polish_fn = polish_fn
        self._image_generator = image_generator
        self._video_generator = video_generator
        self._x_publish_fn = x_publish_fn
        self._safety_evaluator = safety_evaluator
        self._generate_hmac: Callable[..., str] = hmac_generator or generate_hmac_token
        self._verify_hmac: Callable[..., bool] = hmac_verifier or verify_hmac_token
        self._custom_env_status_fn = env_status_fn is not None
        self._env_status_fn = env_status_fn or _default_env_status
        self._catalog_service: ModelCatalogProtocol | None = catalog_service

        resolved_store = _resolve_x_token_store(
            campaigns_db_path=self._campaigns_db_path,
            x_token_store=x_token_store,
            x_token_store_path=x_token_store_path,
        )
        self._x_service = XAccountService(
            token_store=resolved_store,
            http_client=x_http_client,
        )
        self._x_token_store = self._x_service.token_store
        self._x_pending_oauth = self._x_service.pending_oauth
        self._x_http_client = x_http_client

        self._store = CampaignStore(self._campaigns_db_path)
        self._stream_hub = CampaignStreamHub()
        self._subscribers = self._stream_hub.subscribers
        self._thinking_node = self._stream_hub.thinking_node

        self._started = False
        self._startup_lock = asyncio.Lock()
        self._checkpointer: object | None = None
        self._checkpointer_cm: object | None = None
        self._checkpointer_init_task: asyncio.Task[object] | None = None

        self._campaigns: dict[str, CampaignDetail] = {}
        self._graphs: dict[str, CompiledGraphProtocol] = {}
        self._tool_registries: dict[str, ToolRegistry] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}

    @property
    def cost_tracker(self) -> CostTracker:
        """Return the shared persistent CostTracker, lazily creating it if needed."""
        if self._cost_tracker is None:
            self._cost_tracker = _build_default_cost_tracker(
                self._cost_ledger_db_path,
                self._global_budget_cap_usd,
            )
        return self._cost_tracker

    async def startup(self) -> None:
        """Open SQLite campaign storage, restore persisted history, and sync budget cap."""
        async with self._startup_lock:
            if self._started:
                return
            restored = await self._store.open_and_restore(set(self._tasks))
            self._campaigns.update(restored)

            tracker = self.cost_tracker
            get_global_cap = getattr(tracker, "get_global_cap", None)
            if callable(get_global_cap):
                hydrated_cap = _as_float(get_global_cap(), self._global_budget_cap_usd)
                if hydrated_cap > 0.0:
                    self._global_budget_cap_usd = hydrated_cap

            self._started = True

    async def shutdown(self) -> None:
        """Cancel active tasks and cleanly close HTTP tool pools and SQLite connections."""
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        for task in tasks:
            with suppress(asyncio.CancelledError, Exception):
                await task
        self._tasks.clear()

        for tid in list(self._tool_registries):
            await self._close_thread_tools(tid)
        self._graphs.clear()
        self._stream_hub.clear()
        self._x_service.close()

        if self._checkpointer_init_task is not None:
            with suppress(asyncio.CancelledError, Exception):
                self._checkpointer = await self._checkpointer_init_task
            self._checkpointer_init_task = None

        if self._checkpointer_cm is not None:
            aexit = getattr(self._checkpointer_cm, "__aexit__", None)
            if callable(aexit):
                with suppress(Exception):
                    await cast("Awaitable[object]", aexit(None, None, None))
            self._checkpointer_cm = None
        elif self._checkpointer is not None:
            conn = getattr(self._checkpointer, "conn", None)
            close_fn = getattr(conn, "close", None)
            if callable(close_fn):
                res = close_fn()
                if inspect.isawaitable(res):
                    with suppress(Exception):
                        await res
        self._checkpointer = None

        async with self._startup_lock:
            await self._store.close()
            self._started = False

    async def _close_thread_tools(self, thread_id: str) -> None:
        """Close any registered HTTP/search tool clients associated with *thread_id*."""
        registry = self._tool_registries.pop(thread_id, None)
        if registry is not None:
            with suppress(Exception):
                await registry.aclose()

    async def _ensure_started(self) -> None:
        """Ensure startup has run before serving any request."""
        if not self._started:
            await self.startup()

    async def _persist_campaign(self, campaign: CampaignDetail) -> None:
        """Persist the latest campaign snapshot into SQLite."""
        self._campaigns[campaign.thread_id] = campaign
        await self._store.persist(campaign)

    # -----------------------------------------------------------------------
    # Stream & activity delegation
    # -----------------------------------------------------------------------

    def _emit_event(
        self,
        campaign: CampaignDetail,
        event_type: EventType,
        *,
        node: str | None = None,
        message: str = "",
        data: dict[str, object] | None = None,
    ) -> PipelineEventItem:
        """Record a pipeline event on the campaign and fan it out to WS subscribers."""
        return self._stream_hub.emit_event(
            campaign,
            event_type,
            node=node,
            message=message,
            data=data,
        )

    def _emit_cost_tick(self, campaign: CampaignDetail) -> None:
        """Emit a ``cost_tick`` WebSocket event with updated campaign and global spend."""
        global_spend, global_cap = self._global_spend_and_cap()
        self._stream_hub.emit_cost_tick(
            campaign,
            global_spend_usd=global_spend,
            global_cap_usd=global_cap,
        )

    def _on_llm_done_cost_sync(self, campaign: CampaignDetail) -> None:
        """Refresh campaign cost and emit a ``cost_tick`` when spend changes."""
        if self._refresh_campaign_cost(campaign):
            self._emit_cost_tick(campaign)

    def _handle_activity_event(self, campaign: CampaignDetail, event: ActivityEvent) -> None:
        """Project a live ``ActivityEvent`` onto ``campaign`` and fan it out over WS."""
        self._stream_hub.handle_activity_event(
            campaign,
            event,
            on_llm_done=self._on_llm_done_cost_sync,
        )

    def _make_activity_callback(self, campaign: CampaignDetail) -> Callable[[ActivityEvent], None]:
        """Return a listener callback binding incoming ``ActivityEvent``s to ``campaign``."""
        return self._stream_hub.make_activity_callback(
            campaign,
            on_llm_done=self._on_llm_done_cost_sync,
        )

    def _record_activity(
        self,
        campaign: CampaignDetail,
        kind: ActivityKind,
        title: str,
        *,
        node: str | None = None,
        detail: str = "",
        meta: dict[str, object] | None = None,
    ) -> None:
        """Create and broadcast an ``ActivityEvent`` directly from ``CampaignManager``."""
        self._stream_hub.record_activity(
            campaign,
            kind,
            title,
            node=node,
            detail=detail,
            meta=meta,
            on_llm_done=self._on_llm_done_cost_sync,
        )

    def subscribe(self, thread_id: str) -> asyncio.Queue[StreamFrame]:
        """Subscribe a WebSocket client to live pipeline and activity events for ``thread_id``."""
        return self._stream_hub.subscribe(thread_id, exists=(thread_id in self._campaigns))

    def unsubscribe(self, thread_id: str, queue: asyncio.Queue[StreamFrame]) -> None:
        """Unsubscribe a WebSocket client queue."""
        self._stream_hub.unsubscribe(thread_id, queue)

    # -----------------------------------------------------------------------
    # Cost & budget management
    # -----------------------------------------------------------------------

    def _refresh_campaign_cost(self, campaign: CampaignDetail) -> bool:
        """Synchronise ``campaign.cost`` from the shared CostTracker."""
        tracker = self.cost_tracker
        prev_total = campaign.cost.total_usd
        total_usd = tracker.total_usd(campaign.thread_id)
        budget_snap = tracker.get_budget(campaign.thread_id)
        call_count = budget_snap.call_count if budget_snap is not None else 0
        by_modality: dict[str, float] = {}

        list_calls_fn = getattr(tracker, "list_calls", None)
        if callable(list_calls_fn):
            raw_calls = list_calls_fn(thread_id=campaign.thread_id, limit=500)
            if isinstance(raw_calls, list):
                call_count = max(call_count, len(raw_calls))
                computed_total = 0.0
                for call in raw_calls:
                    cdict = _to_plain_dict(call)
                    if cdict is None:
                        continue
                    mod = str(cdict.get("modality") or "text")
                    cost_val = _as_float(cdict.get("cost_usd"))
                    by_modality[mod] = round(by_modality.get(mod, 0.0) + cost_val, 6)
                    computed_total += cost_val
                total_usd = max(total_usd, computed_total)

        get_summary_fn = getattr(tracker, "get_summary", None)
        if not by_modality and callable(get_summary_fn):
            summary = _to_plain_dict(get_summary_fn(campaign.thread_id))
            if summary is not None and isinstance(summary.get("by_modality"), Mapping):
                for key, val in cast("Mapping[str, object]", summary["by_modality"]).items():
                    by_modality[str(key)] = round(_as_float(val), 6)

        campaign.cost = CampaignCostDetail(
            total_usd=round(total_usd, 6),
            cap_usd=campaign.config.budget_cap_usd,
            call_count=call_count,
            by_modality=by_modality,
        )
        return abs(campaign.cost.total_usd - prev_total) > _COST_EPSILON

    def _global_spend_and_cap(self) -> tuple[float, float]:
        """Return ``(global_spend_usd, global_cap_usd)`` from the shared CostTracker."""
        tracker = self.cost_tracker
        get_global_spend = getattr(tracker, "get_global_spend", None)
        get_global_cap = getattr(tracker, "get_global_cap", None)
        if callable(get_global_spend):
            spend = _as_float(get_global_spend())
        else:
            spend = sum(c.cost.total_usd for c in self._campaigns.values())
        if callable(get_global_cap):
            cap = _as_float(get_global_cap(), self._global_budget_cap_usd)
        else:
            cap = self._global_budget_cap_usd
        return round(spend, 6), round(cap, 6)

    def _set_tracker_global_cap(self, cap_usd: float) -> float:
        """Persist and apply a new global budget cap on the shared CostTracker."""
        new_cap = round(float(cap_usd), 6)
        tracker = self.cost_tracker
        set_fn = getattr(tracker, "set_global_cap", None)
        if callable(set_fn):
            new_cap = float(set_fn(new_cap))
        elif hasattr(tracker, "_global_cap_usd"):
            tracker._global_cap_usd = new_cap
        self._global_budget_cap_usd = new_cap
        return new_cap

    def _set_tracker_thread_cap(self, thread_id: str, cap_usd: float) -> float:
        """Persist and apply a per-campaign budget cap on the shared CostTracker."""
        new_cap = round(float(cap_usd), 6)
        tracker = self.cost_tracker
        set_fn = getattr(tracker, "set_thread_cap", None)
        if callable(set_fn):
            return float(set_fn(thread_id, new_cap))
        campaigns_map = getattr(tracker, "_campaigns", None)
        if isinstance(campaigns_map, dict) and thread_id in campaigns_map:
            campaigns_map[thread_id].cap_usd = new_cap
        return new_cap

    async def update_global_budget_cap(self, global_cap_usd: float) -> BudgetResponse:
        """Update and persist the studio global budget cap in USD."""
        await self._ensure_started()
        if not math.isfinite(global_cap_usd) or global_cap_usd <= 0.0:
            msg = f"global_cap_usd must be finite and positive, got {global_cap_usd!r}"
            raise CampaignValidationError(msg)
        self._set_tracker_global_cap(global_cap_usd)
        return await self.get_budget()

    async def get_budget(self) -> BudgetResponse:
        """Return cumulative global spend, exact SQL breakdowns, and recent call history."""
        await self._ensure_started()
        tracker = self.cost_tracker
        global_spend, global_cap = self._global_spend_and_cap()
        by_modality: dict[str, float] = {}
        by_model: dict[str, float] = {}
        used_sql_summary = False

        get_global_summary = getattr(tracker, "get_global_summary", None)
        if callable(get_global_summary):
            summary = _to_plain_dict(get_global_summary())
            if summary is not None:
                global_spend = round(_as_float(summary.get("global_spend_usd"), global_spend), 6)
                global_cap = round(_as_float(summary.get("global_cap_usd"), global_cap), 6)
                raw_mod = summary.get("by_modality")
                raw_model = summary.get("by_model")
                if isinstance(raw_mod, Mapping):
                    by_modality = {
                        str(k): round(_as_float(v), 6)
                        for k, v in cast("Mapping[str, object]", raw_mod).items()
                    }
                if isinstance(raw_model, Mapping):
                    by_model = {
                        str(k): round(_as_float(v), 6)
                        for k, v in cast("Mapping[str, object]", raw_model).items()
                    }
                used_sql_summary = True

        calls: list[BudgetCallItem] = []
        list_calls_fn = getattr(tracker, "list_calls", None)
        if callable(list_calls_fn):
            raw_calls = list_calls_fn(thread_id=None, limit=200)
            if isinstance(raw_calls, list):
                for idx, entry in enumerate(raw_calls):
                    cdict = _to_plain_dict(entry)
                    if cdict is None:
                        continue
                    cost_val = max(0.0, _as_float(cdict.get("cost_usd")))
                    mod = str(cdict.get("modality") or "text")
                    model_name = str(cdict.get("model") or DEFAULT_REASONING_MODEL)
                    if not used_sql_summary:
                        by_modality[mod] = round(by_modality.get(mod, 0.0) + cost_val, 6)
                        by_model[model_name] = round(by_model.get(model_name, 0.0) + cost_val, 6)
                    calls.append(
                        BudgetCallItem(
                            id=str(cdict.get("id", idx + 1)),
                            thread_id=str(cdict.get("thread_id", "")),
                            agent=str(cdict.get("agent", "")),
                            model=model_name,
                            modality=mod,
                            cost_usd=round(cost_val, 6),
                            prompt_tokens=max(0, _as_int(cdict.get("prompt_tokens"))),
                            completion_tokens=max(0, _as_int(cdict.get("completion_tokens"))),
                            latency_ms=max(0, _as_int(cdict.get("latency_ms"))),
                            status=str(cdict.get("status", "ok")),
                            created_at=str(cdict.get("created_at") or cdict.get("timestamp") or ""),
                        )
                    )
        return BudgetResponse(
            global_spend_usd=global_spend,
            global_cap_usd=global_cap,
            by_modality=by_modality,
            by_model=by_model,
            calls=calls,
        )

    # -----------------------------------------------------------------------
    # Provider catalog, Health & X OAuth delegation
    # -----------------------------------------------------------------------

    def set_catalog_service(self, service: ModelCatalogProtocol) -> None:
        """Inject or replace the ``ModelCatalogService`` (used by ``create_app`` DI)."""
        self._catalog_service = service

    def _get_or_create_catalog_service(self) -> ModelCatalogProtocol | None:
        """Return the injected or lazily constructed ``ModelCatalogService``."""
        if self._catalog_service is not None:
            return self._catalog_service
        try:
            mod = importlib.import_module("openxagent.llm.catalog")
            cls = getattr(mod, "ModelCatalogService", None)
            if cls is not None:
                self._catalog_service = cast("ModelCatalogProtocol", cls())
                return self._catalog_service
        except Exception:
            logger.debug("model_catalog_service_unavailable_falling_back")
        return None

    async def get_provider_models(
        self,
        *,
        provider: ProviderName = DEFAULT_PROVIDER,
        refresh: bool = False,
    ) -> ProviderModelsResponse:
        """Fetch live or cached reasoning, image, and video models for ``provider``."""
        await self._ensure_started()
        service = self._get_or_create_catalog_service()
        if service is None:
            return _curated_fallback_catalog(provider)
        try:
            raw = await service.get_catalog(provider=provider, refresh=refresh)
        except Exception:
            logger.warning("provider_catalog_fetch_failed", provider=provider)
            return _curated_fallback_catalog(provider)
        return _coerce_catalog_response(raw, provider)

    async def get_health(self) -> HealthResponse:
        """Return runtime version, configured Settings models/thinking level, and credentials."""
        await self._ensure_started()
        openrouter_ok, gemini_ok, x_ok = _unpack_env_status(self._env_status_fn())
        if not self._custom_env_status_fn:
            x_ok = has_x_write_credentials(self._x_token_store)
        default_provider: ProviderName = DEFAULT_PROVIDER
        default_thinking: ThinkingLevel = DEFAULT_THINKING_LEVEL
        configured_x_backend = "auto"
        grok_x_model = DEFAULT_GROK_X_SEARCH_MODEL
        x_bearer_ok = resolve_x_bearer_token() is not None
        loaded_settings: object | None = None

        with suppress(Exception):
            settings = get_settings()
            loaded_settings = settings
            raw_prov = str(getattr(settings, "llm_provider", DEFAULT_PROVIDER))
            if raw_prov in {"openrouter", "gemini"}:
                default_provider = cast("ProviderName", raw_prov)
            raw_think = str(getattr(settings, "thinking_level", DEFAULT_THINKING_LEVEL))
            if raw_think in THINKING_LEVELS:
                default_thinking = raw_think
            configured_x_backend = (
                str(getattr(settings, "x_search_backend", "auto")).strip().lower() or "auto"
            )
            grok_x_model = (
                str(getattr(settings, "grok_x_search_model", DEFAULT_GROK_X_SEARCH_MODEL)).strip()
                or DEFAULT_GROK_X_SEARCH_MODEL
            )
            if str(getattr(settings, "x_bearer_token", "") or "").strip():
                x_bearer_ok = True

        active_x_backend: XSearchBackendStatus
        if configured_x_backend == "grok":
            active_x_backend = "grok" if openrouter_ok else "none"
        elif configured_x_backend == "x_api":
            active_x_backend = "x_api" if x_bearer_ok else "none"
        else:
            active_x_backend = "grok" if openrouter_ok else ("x_api" if x_bearer_ok else "none")

        return HealthResponse(
            status="ok",
            python=platform.python_version(),
            default_provider=default_provider,
            default_thinking_level=default_thinking,
            models=_resolve_health_models(loaded_settings, default_provider),
            providers=ProvidersStatusInfo(
                openrouter=ProviderStatusInfo(configured=openrouter_ok),
                gemini=ProviderStatusInfo(configured=gemini_ok),
            ),
            openrouter_configured=openrouter_ok,
            gemini_configured=gemini_ok,
            x_configured=x_ok,
            x_search_backend=active_x_backend,
            grok_x_search_model=grok_x_model,
        )

    async def get_x_status(self) -> XConnectionStatusResponse:
        """Return current X User-Context publishing readiness and OAuth setup metadata."""
        await self._ensure_started()
        return self._x_service.get_status()

    async def save_x_credentials(self, req: XSaveCredentialsRequest) -> XConnectionStatusResponse:
        """Validate, optionally live-verify, and persist X credentials in ``x_tokens.sqlite``."""
        await self._ensure_started()
        return await self._x_service.save_credentials(req)

    async def verify_x_connection(self) -> XVerifyResponse:
        """Verify live X User-Context credentials against ``GET /2/users/me``."""
        await self._ensure_started()
        return await self._x_service.verify_connection()

    async def start_x_oauth(
        self,
        *,
        redirect_uri: str | None = None,
        include_media_scope: bool = True,
        auth_host: XAuthHost = "x.com",
    ) -> XOAuthStartResponse:
        """Start an X OAuth 2.0 PKCE browser authorization flow."""
        await self._ensure_started()
        return self._x_service.start_oauth(
            redirect_uri=redirect_uri,
            include_media_scope=include_media_scope,
            auth_host=auth_host,
        )

    async def complete_x_oauth_callback(self, *, code: str, state: str) -> XOAuth2TokenRecord:
        """Exchange PKCE code, fetch ``@username``, and persist OAuth 2.0 tokens."""
        await self._ensure_started()
        return await self._x_service.complete_oauth_callback(code=code, state=state)

    async def disconnect_x(self) -> XOAuthDisconnectResponse:
        """Clear stored X OAuth 2.0 and OAuth 1.0a User-Context credentials."""
        await self._ensure_started()
        return self._x_service.disconnect()

    # -----------------------------------------------------------------------
    # Campaigns CRUD & Workflow Actions
    # -----------------------------------------------------------------------

    async def list_campaigns(self) -> CampaignListResponse:
        """Return all persisted campaigns ordered newest first plus global budget totals."""
        await self._ensure_started()
        ordered = sorted(
            self._campaigns.values(),
            key=lambda c: c.created_at,
            reverse=True,
        )
        for camp in ordered:
            self._refresh_campaign_cost(camp)
        global_spend, global_cap = self._global_spend_and_cap()
        return CampaignListResponse(
            campaigns=[summarize_campaign(c) for c in ordered],
            global_spend_usd=global_spend,
            global_cap_usd=global_cap,
        )

    async def get_campaign(self, thread_id: str) -> CampaignDetail:
        """Return the full ``CampaignDetail`` for ``thread_id``."""
        await self._ensure_started()
        campaign = self._require_campaign(thread_id)
        campaign.resumable = campaign.status in RESUMABLE_STATUSES
        self._refresh_campaign_cost(campaign)
        return campaign.model_copy(deep=True)

    async def create_campaign(self, req: CreateCampaignRequest) -> CreateCampaignResponse:
        """Create a campaign record, enforce pre-flight budget, and start async execution."""
        await self._ensure_started()
        thread_id = f"camp_{uuid4().hex[:12]}"
        try:
            _check_tracker_budget(self.cost_tracker, thread_id, estimated_usd=0.0)
        except BudgetExceededError as exc:
            msg = f"Global budget cap reached: {exc}"
            raise CampaignBudgetError(msg) from exc

        now = utc_now_iso()
        def_reasoning, def_image, def_video = default_models_for_provider(req.provider)
        reasoning_model = (req.reasoning_model or "").strip() or def_reasoning
        image_model = (req.image_model or "").strip() or def_image
        video_model = (req.video_model or "").strip() or def_video

        config = CampaignConfig(
            mode=req.mode,
            pause_for_topic=req.pause_for_topic,
            generate_images=req.generate_images,
            generate_video=req.generate_video,
            image_count=req.image_count,
            image_resolution=req.image_resolution,
            image_aspect_ratio=req.image_aspect_ratio,
            image_background=req.image_background,
            image_output_format=req.image_output_format,
            image_output_quality=req.image_output_quality,
            image_style_preset=req.image_style_preset,
            image_negative_prompt=req.image_negative_prompt,
            image_seed=req.image_seed,
            budget_cap_usd=min(req.budget_cap_usd, self._global_budget_cap_usd),
            provider=req.provider,
            reasoning_model=reasoning_model,
            image_model=image_model,
            video_model=video_model,
            thinking_level=req.thinking_level,
            video_resolution=req.video_resolution,
            video_aspect_ratio=req.video_aspect_ratio,
            video_duration_s=req.video_duration_s,
            video_generate_audio=req.video_generate_audio,
            video_audio_prompt=req.video_audio_prompt,
            video_fps=req.video_fps,
            video_camera_motion=req.video_camera_motion,
            video_negative_prompt=req.video_negative_prompt,
            video_seed=req.video_seed,
        )
        self._set_tracker_thread_cap(thread_id, config.budget_cap_usd)
        campaign = CampaignDetail(
            thread_id=thread_id,
            demand=req.demand.strip(),
            mode=req.mode,
            status="running",
            active_node="guard",
            provider=config.provider,
            reasoning_model=config.reasoning_model,
            image_model=config.image_model,
            video_model=config.video_model,
            thinking_level=config.thinking_level,
            created_at=now,
            updated_at=now,
            config=config,
            cost=CampaignCostDetail(cap_usd=config.budget_cap_usd),
        )
        self._emit_event(
            campaign,
            "node_start",
            node="guard",
            message="Campaign started",
            data={
                "mode": req.mode,
                "pause_for_topic": req.pause_for_topic,
                "provider": config.provider,
                "thinking_level": config.thinking_level,
            },
        )
        await self._persist_campaign(campaign)

        initial_state = build_initial_graph_state(campaign)
        self._thinking_node[thread_id] = "guard"
        await self._spawn_pipeline_task(thread_id, initial_state)
        return CreateCampaignResponse(thread_id=thread_id, status=campaign.status)

    @staticmethod
    def _apply_resume_media_overrides(
        campaign: CampaignDetail,
        req: ResumeCampaignRequest,
        overrides: dict[str, object],
    ) -> bool:
        """Apply optional image/video parameter overrides from ``ResumeCampaignRequest``."""
        media_fields = (
            "generate_images",
            "generate_video",
            "image_count",
            "image_resolution",
            "image_aspect_ratio",
            "image_background",
            "image_output_format",
            "image_output_quality",
            "image_style_preset",
            "image_negative_prompt",
            "image_seed",
            "video_resolution",
            "video_aspect_ratio",
            "video_duration_s",
            "video_generate_audio",
            "video_audio_prompt",
            "video_fps",
            "video_camera_motion",
            "video_negative_prompt",
            "video_seed",
        )
        graph_state_keys = {"generate_images", "generate_video", "image_count"}
        changed = False
        for field_name in media_fields:
            val = getattr(req, field_name)
            if val is not None:
                setattr(campaign.config, field_name, val)
                changed = True
                if field_name in graph_state_keys:
                    overrides[field_name] = val
        return changed

    def _apply_resume_budget_overrides(
        self,
        campaign: CampaignDetail,
        req: ResumeCampaignRequest,
    ) -> bool:
        """Apply and persist global & per-thread budget cap overrides before pre-flight."""
        cap_changed = False
        if req.global_cap_usd is not None:
            self._set_tracker_global_cap(req.global_cap_usd)
            cap_changed = True

        if req.budget_cap_usd is not None:
            new_cap = float(req.budget_cap_usd)
            campaign.config.budget_cap_usd = new_cap
            campaign.cost.cap_usd = new_cap
            self._set_tracker_thread_cap(campaign.thread_id, new_cap)
            cap_changed = True

        if req.budget_cap_usd is not None or req.global_cap_usd is not None:
            global_spend, global_cap = self._global_spend_and_cap()
            if global_spend >= global_cap - _COST_EPSILON:
                new_thread_cap = campaign.config.budget_cap_usd
                needed_global = max(
                    self._global_budget_cap_usd,
                    global_cap,
                    global_spend + max(new_thread_cap - campaign.cost.total_usd, 1.0),
                )
                self._set_tracker_global_cap(round(needed_global, 2))
                cap_changed = True
        return cap_changed

    def _apply_resume_overrides(
        self,
        campaign: CampaignDetail,
        req: ResumeCampaignRequest,
    ) -> dict[str, object]:
        """Apply optional resume config overrides and return changed LangGraph state keys."""
        overrides: dict[str, object] = {}
        provider_changed = req.provider is not None and req.provider != campaign.provider
        new_provider: ProviderName = req.provider or campaign.provider
        def_reasoning, def_image, def_video = default_models_for_provider(new_provider)

        if provider_changed:
            campaign.provider = new_provider
            campaign.config.provider = new_provider
            overrides["llm_provider"] = new_provider

        req_reasoning = (req.reasoning_model or "").strip()
        if req_reasoning:
            campaign.reasoning_model = req_reasoning
            campaign.config.reasoning_model = req_reasoning
            overrides["reasoning_model"] = req_reasoning
        elif provider_changed:
            campaign.reasoning_model = def_reasoning
            campaign.config.reasoning_model = def_reasoning
            overrides["reasoning_model"] = def_reasoning

        req_image = (req.image_model or "").strip()
        if req_image:
            campaign.image_model = req_image
            campaign.config.image_model = req_image
            overrides["image_model"] = req_image
        elif provider_changed:
            campaign.image_model = def_image
            campaign.config.image_model = def_image
            overrides["image_model"] = def_image

        req_video = (req.video_model or "").strip()
        if req_video:
            campaign.video_model = req_video
            campaign.config.video_model = req_video
            overrides["video_model"] = req_video
        elif provider_changed:
            campaign.video_model = def_video
            campaign.config.video_model = def_video
            overrides["video_model"] = def_video

        if req.thinking_level is not None:
            campaign.thinking_level = req.thinking_level
            campaign.config.thinking_level = req.thinking_level
            overrides["thinking_level"] = req.thinking_level

        media_changed = self._apply_resume_media_overrides(campaign, req, overrides)
        cap_changed = self._apply_resume_budget_overrides(campaign, req)

        if overrides or media_changed or cap_changed:
            self._graphs.pop(campaign.thread_id, None)
        return overrides

    @staticmethod
    def _hydrate_from_snapshot_values(campaign: CampaignDetail, snapshot: object) -> None:
        """Backfill missing campaign artefacts from saved checkpoint ``snapshot.values``."""
        values = getattr(snapshot, "values", None)
        if not isinstance(values, Mapping):
            return
        plain = cast("Mapping[str, object]", values)
        project_discovery_delta(campaign, plain)
        project_content_delta(campaign, campaign.last_completed_node or "writer", plain)
        project_review_delta(campaign, plain)

    async def _resume_from_snapshot(
        self,
        campaign: CampaignDetail,
        graph: CompiledGraphProtocol,
        config: dict[str, object],
        snapshot: object | None,
        state_overrides: dict[str, object],
    ) -> CampaignDetail:
        """Dispatch checkpoint resume across Case A (interrupt), Case B (next), or Case C."""
        thread_id = campaign.thread_id

        pending_interrupts = extract_snapshot_interrupts(snapshot)
        if pending_interrupts:
            campaign.error = None
            self._hydrate_from_snapshot_values(campaign, snapshot)
            self._handle_interrupt_chunk(campaign, pending_interrupts)
            is_topic = (
                campaign.interrupt is not None and campaign.interrupt.kind == "topic_selection"
            )
            label = "topic selection" if is_topic else "human review"
            self._record_activity(
                campaign,
                "activity",
                f"Restored waiting checkpoint ({label})",
                node=campaign.active_node,
                meta={"resume_mode": "interrupt_restore", "status": campaign.status},
            )
            await self._persist_campaign(campaign)
            return campaign.model_copy(deep=True)

        next_nodes = extract_snapshot_next_nodes(snapshot)
        if next_nodes:
            next_node = next_nodes[0]
            if state_overrides:
                aupdate = getattr(graph, "aupdate_state", None)
                if callable(aupdate):
                    with suppress(Exception):
                        await cast("Awaitable[object]", aupdate(config, state_overrides))
            campaign.error = None
            campaign.interrupt = None
            campaign.status = "running"
            campaign.resumable = False
            campaign.active_node = next_node
            campaign.live_thinking = ""
            self._thinking_node[thread_id] = next_node
            self._record_activity(
                campaign,
                "activity",
                f"Resuming from checkpoint (next: {next_node})",
                node=next_node,
                detail=f"Last completed: {campaign.last_completed_node or 'start'}",
                meta={"resume_mode": "checkpoint", "next_node": next_node},
            )
            self._emit_event(
                campaign,
                "node_start",
                node=next_node,
                message=f"Resuming from checkpoint (next: {next_node})",
                data={"resume_mode": "checkpoint", "next_node": next_node},
            )
            await self._persist_campaign(campaign)
            await self._spawn_pipeline_task(thread_id, None)
            return campaign.model_copy(deep=True)

        campaign.error = None
        campaign.interrupt = None
        campaign.status = "running"
        campaign.resumable = False
        campaign.active_node = "guard"
        campaign.live_thinking = ""
        self._thinking_node[thread_id] = "guard"
        self._record_activity(
            campaign,
            "activity",
            "Restarting campaign from saved brief (no checkpoint)",
            node="guard",
            meta={"resume_mode": "restart"},
        )
        self._emit_event(
            campaign,
            "node_start",
            node="guard",
            message="Restarting campaign from start",
            data={"resume_mode": "restart"},
        )
        await self._persist_campaign(campaign)
        await self._spawn_pipeline_task(thread_id, build_initial_graph_state(campaign))
        return campaign.model_copy(deep=True)

    async def resume_campaign(
        self,
        thread_id: str,
        req: ResumeCampaignRequest | None = None,
    ) -> CampaignDetail:
        """Resume any interrupted, failed, or capped campaign from its saved checkpoint."""
        await self._ensure_started()
        async with self._store.lock_for(thread_id):
            campaign = self._require_campaign(thread_id)
            resume_req = req or ResumeCampaignRequest()

            if campaign.status == "running":
                msg = f"Campaign '{thread_id}' is already running"
                raise CampaignConflictError(msg)
            if campaign.status in {"awaiting_topic", "awaiting_review"}:
                return await self.get_campaign(thread_id)
            if campaign.status not in RESUMABLE_STATUSES:
                msg = f"Campaign '{thread_id}' is not resumable (status={campaign.status})"
                raise CampaignConflictError(msg)

            prior_status = campaign.status
            self._refresh_campaign_cost(campaign)
            had_graph = thread_id in self._graphs
            state_overrides = self._apply_resume_overrides(campaign, resume_req)
            if had_graph and thread_id not in self._graphs:
                await self._close_thread_tools(thread_id)

            prev_task = self._tasks.get(thread_id)
            if prev_task is not None and not prev_task.done():
                with suppress(asyncio.CancelledError, Exception):
                    await asyncio.wait_for(asyncio.shield(prev_task), timeout=2.0)

            graph = await self._get_or_create_graph(campaign)
            config: dict[str, object] = {"configurable": {"thread_id": thread_id}}
            snapshot: object | None = None
            with suppress(Exception):
                snapshot = await graph.aget_state(config)

            if not extract_snapshot_interrupts(snapshot):
                self._refresh_campaign_cost(campaign)
                try:
                    _check_tracker_budget(self.cost_tracker, thread_id, estimated_usd=0.0)
                except BudgetExceededError as exc:
                    msg = f"Budget cap exceeded before resume: {exc}"
                    raise CampaignBudgetError(msg) from exc
                if (
                    prior_status == "capped"
                    and campaign.cost.total_usd >= campaign.config.budget_cap_usd - _COST_EPSILON
                ):
                    msg = (
                        f"Campaign budget cap (${campaign.config.budget_cap_usd:.2f}) reached "
                        f"(spent ${campaign.cost.total_usd:.4f}); raise budget_cap_usd to resume"
                    )
                    raise CampaignBudgetError(msg)

            return await self._resume_from_snapshot(
                campaign, graph, config, snapshot, state_overrides
            )

    async def select_topic(
        self,
        thread_id: str,
        req: SelectTopicRequest,
    ) -> CampaignDetail:
        """Select a proposed topic angle and resume the LangGraph ``topic_checkpoint``."""
        await self._ensure_started()
        async with self._store.lock_for(thread_id):
            campaign = self._require_campaign(thread_id)
            if campaign.status != "awaiting_topic":
                msg = f"Campaign '{thread_id}' is not awaiting topic (status={campaign.status})"
                raise CampaignConflictError(msg)

            selected: TopicAlternativeItem | None = None
            if campaign.topic_alternatives:
                if req.index >= len(campaign.topic_alternatives):
                    msg = (
                        f"Topic index {req.index} out of range "
                        f"(0..{len(campaign.topic_alternatives) - 1})"
                    )
                    raise CampaignValidationError(msg)
                chosen = campaign.topic_alternatives[req.index]
                selected = chosen.model_copy(
                    update={
                        "title": req.custom_title or chosen.title,
                        "angle": req.custom_angle or chosen.angle,
                    }
                )
            elif req.custom_title:
                selected = TopicAlternativeItem(
                    index=req.index,
                    title=req.custom_title,
                    angle=req.custom_angle or req.custom_title,
                )
            else:
                msg = "No topic alternatives available and no custom_title provided"
                raise CampaignValidationError(msg)

            campaign.selected_topic = selected
            campaign.status = "running"
            campaign.resumable = False
            campaign.interrupt = None
            campaign.active_node = "researcher"
            campaign.live_thinking = ""
            self._thinking_node[thread_id] = "researcher"
            self._emit_event(
                campaign,
                "state_update",
                node="topic_checkpoint",
                message=f"Selected angle: {selected.title}",
                data={"selected_topic": selected.model_dump(mode="json")},
            )
            await self._persist_campaign(campaign)

            decision = _build_topic_decision_payload(req)
            await self._spawn_pipeline_task(thread_id, Command(resume=decision))
            return campaign.model_copy(deep=True)

    async def _patch_thread_unlocked(
        self,
        campaign: CampaignDetail,
        req: PatchThreadRequest,
    ) -> CampaignDetail:
        """Apply inline thread edits while caller holds ``self._store.lock_for(thread_id)``.

        Whenever tweet text mutates (``new_posts != old_posts``), invalidates
        ``safety`` and ``human_approved`` (and downgrades ``approved`` status to
        ``awaiting_review``) so edited text can never bypass safety/approval gates.
        """
        cleaned_posts = list(req.posts)
        prev_thread = campaign.x_thread or XThreadDetail()
        old_posts = list(prev_thread.posts)
        attachments = (
            dict(req.attachments) if req.attachments is not None else dict(prev_thread.attachments)
        )

        if req.attachments is not None:
            asset_to_tweet: dict[str, int] = {}
            for tweet_idx, asset_ids in req.attachments.items():
                for aid in asset_ids:
                    asset_to_tweet[aid] = tweet_idx
            for asset in campaign.media:
                asset.attached_tweet_index = asset_to_tweet.get(asset.asset_id)

        text_changed = cleaned_posts != old_posts
        if text_changed:
            campaign.safety = None
            campaign.human_approved = False
            if campaign.status == "approved":
                campaign.status = "awaiting_review"

        campaign.x_thread = XThreadDetail(
            posts=cleaned_posts,
            hashtags=_extract_hashtags(cleaned_posts) or prev_thread.hashtags,
            estimated_impressions=prev_thread.estimated_impressions,
            attachments=attachments,
        )
        campaign.draft_markdown = _render_thread_markdown(cleaned_posts)
        append_draft_history(
            campaign,
            cleaned_posts,
            campaign.draft_markdown,
            source="user_edit",
            note="Inline composer edit",
        )
        self._emit_event(
            campaign,
            "state_update",
            node="editor",
            message="Saved inline thread edits",
            data={
                "tweet_count": len(cleaned_posts),
                "safety_invalidated": text_changed,
            },
        )
        await self._persist_campaign(campaign)
        return campaign.model_copy(deep=True)

    async def patch_thread(
        self,
        thread_id: str,
        req: PatchThreadRequest,
    ) -> CampaignDetail:
        """Persist inline user tweet edits and tweet-to-media attachments."""
        await self._ensure_started()
        async with self._store.lock_for(thread_id):
            campaign = self._require_campaign(thread_id)
            return await self._patch_thread_unlocked(campaign, req)

    async def polish_thread(
        self,
        thread_id: str,
        req: PolishRequest,
    ) -> CampaignDetail:
        """Run Gemini Neon AI polish on the entire thread or a single tweet."""
        await self._ensure_started()
        async with self._store.lock_for(thread_id):
            campaign = self._require_campaign(thread_id)
            if campaign.x_thread is None or not campaign.x_thread.posts:
                msg = f"Campaign '{thread_id}' has no X thread draft to polish yet"
                raise CampaignConflictError(msg)

            posts = list(campaign.x_thread.posts)
            if req.tweet_index is not None and req.tweet_index >= len(posts):
                msg = f"tweet_index {req.tweet_index} out of range (0..{len(posts) - 1})"
                raise CampaignValidationError(msg)

            try:
                _check_tracker_budget(
                    self.cost_tracker,
                    thread_id,
                    estimated_usd=_DEFAULT_POLISH_ESTIMATE_USD,
                )
            except BudgetExceededError as exc:
                campaign.status = "capped"
                campaign.error = str(exc)
                await self._persist_campaign(campaign)
                msg = f"Budget cap exceeded before polish: {exc}"
                raise CampaignBudgetError(msg) from exc

            try:
                with activity_scope(self._make_activity_callback(campaign), node="editor"):
                    if self._polish_fn is not None:
                        polished_posts = await self._polish_fn(
                            posts,
                            req.instruction,
                            req.tweet_index,
                            thread_id,
                        )
                    else:
                        polished_posts = await self._default_polish(campaign, posts, req)
            except BudgetExceededError as exc:
                campaign.status = "capped"
                campaign.error = str(exc)
                await self._persist_campaign(campaign)
                msg = f"Budget cap exceeded during polish: {exc}"
                raise CampaignBudgetError(msg) from exc

            if not polished_posts:
                msg = "Polish returned an empty thread"
                raise CampaignValidationError(msg)

            text_changed = polished_posts != posts
            if text_changed:
                campaign.safety = None
                campaign.human_approved = False
                if campaign.status == "approved":
                    campaign.status = "awaiting_review"

            campaign.x_thread = campaign.x_thread.model_copy(
                update={
                    "posts": polished_posts,
                    "hashtags": _extract_hashtags(polished_posts) or campaign.x_thread.hashtags,
                }
            )
            campaign.draft_markdown = _render_thread_markdown(polished_posts)
            append_draft_history(
                campaign,
                polished_posts,
                campaign.draft_markdown,
                source="polish",
                note=req.instruction,
            )
            if self._refresh_campaign_cost(campaign):
                self._emit_cost_tick(campaign)
            self._emit_event(
                campaign,
                "state_update",
                node="editor",
                message=f"Polished draft: {req.instruction}",
                data={
                    "tweet_index": req.tweet_index,
                    "version": len(campaign.draft_history),
                    "safety_invalidated": text_changed,
                },
            )
            await self._persist_campaign(campaign)
            return campaign.model_copy(deep=True)

    async def regenerate_media(
        self,
        thread_id: str,
        req: RegenerateMediaRequest,
    ) -> RegenerateMediaResponse:
        """Generate or regenerate a Nano Banana 3 image or Google Omni 1.2 Flash video asset."""
        await self._ensure_started()
        async with self._store.lock_for(thread_id):
            campaign = self._require_campaign(thread_id)
            if req.kind == "video":
                vid_res = req.video_resolution or req.resolution or campaign.config.video_resolution
                vid_dur = (
                    req.video_duration_s
                    if req.video_duration_s is not None
                    else (
                        req.duration_s
                        if req.duration_s is not None
                        else campaign.config.video_duration_s
                    )
                )
                estimate = _estimate_video_usd(vid_res, vid_dur)
            else:
                img_res = req.image_resolution or req.resolution or campaign.config.image_resolution
                estimate = _IMAGE_RESOLUTION_ESTIMATE_USD.get(img_res, _DEFAULT_IMAGE_ESTIMATE_USD)
            try:
                _check_tracker_budget(self.cost_tracker, thread_id, estimated_usd=estimate)
            except BudgetExceededError as exc:
                campaign.status = "capped"
                campaign.error = str(exc)
                await self._persist_campaign(campaign)
                msg = f"Budget cap exceeded before media generation: {exc}"
                raise CampaignBudgetError(msg) from exc

            asset = await self._invoke_media_generator(campaign, req)
            asset = self._upsert_media_asset(campaign, req, asset)

            sync_media_attachments_to_thread(campaign)
            if self._refresh_campaign_cost(campaign):
                self._emit_cost_tick(campaign)
            self._emit_event(
                campaign,
                "state_update",
                node="visual",
                message=f"Generated {req.kind} asset",
                data={"asset_id": asset.asset_id, "kind": asset.kind, "url": asset.url},
            )
            await self._persist_campaign(campaign)
            return RegenerateMediaResponse(
                asset=asset,
                media=list(campaign.media),
                cost=campaign.cost,
            )

    async def _invoke_media_generator(
        self,
        campaign: CampaignDetail,
        req: RegenerateMediaRequest,
    ) -> MediaAssetItem:
        """Dispatch to the image or video generator while translating budget/upstream errors."""
        thread_id = campaign.thread_id
        try:
            with activity_scope(self._make_activity_callback(campaign), node="visual"):
                if req.kind == "image":
                    if self._image_generator is not None:
                        return await self._image_generator(req, thread_id, self.drafts_dir)
                    return await self._default_generate_image(campaign, req)
                if self._video_generator is not None:
                    return await self._video_generator(req, thread_id, self.drafts_dir)
                return await self._default_generate_video(campaign, req)
        except BudgetExceededError as exc:
            campaign.status = "capped"
            campaign.error = str(exc)
            await self._persist_campaign(campaign)
            msg = f"Budget cap exceeded during media generation: {exc}"
            raise CampaignBudgetError(msg) from exc
        except MediaGenerationError:
            raise
        except Exception as exc:
            msg = f"Media generation failed: {exc}"
            raise MediaGenerationError(msg) from exc

    @staticmethod
    def _upsert_media_asset(
        campaign: CampaignDetail,
        req: RegenerateMediaRequest,
        asset: MediaAssetItem,
    ) -> MediaAssetItem:
        """Replace an existing campaign media item by ``asset_id`` or append a new one."""
        req_style = req.style or req.style_preset or req.image_style_preset or asset.style
        req_ratio = (
            (req.image_aspect_ratio if req.kind == "image" else req.video_aspect_ratio)
            or (req.aspect_ratio if "aspect_ratio" in req.model_fields_set else None)
            or asset.aspect_ratio
            or req.aspect_ratio
        )
        req_res = (
            (req.image_resolution if req.kind == "image" else req.video_resolution)
            or req.resolution
            or asset.resolution
        )
        req_fmt = req.image_output_format or req.output_format or asset.output_format
        req_fps = req.video_fps or req.fps or asset.fps
        req_audio = (
            asset.has_audio
            if asset.has_audio is not None
            else (
                req.video_generate_audio
                if req.video_generate_audio is not None
                else req.generate_audio
            )
        )
        req_seed = (
            asset.seed
            if asset.seed is not None
            else (
                (req.image_seed if req.kind == "image" else req.video_seed)
                if (req.image_seed if req.kind == "image" else req.video_seed) is not None
                else req.seed
            )
        )
        meta_updates: dict[str, object] = {
            "style": req_style,
            "aspect_ratio": req_ratio,
            "resolution": req_res,
            "output_format": req_fmt,
            "fps": req_fps,
            "has_audio": req_audio,
            "seed": req_seed,
        }
        if req.asset_id is not None:
            for idx, existing in enumerate(campaign.media):
                if existing.asset_id == req.asset_id:
                    target_tweet = (
                        req.attached_tweet_index
                        if req.attached_tweet_index is not None
                        else existing.attached_tweet_index
                    )
                    updated = asset.model_copy(
                        update={
                            "asset_id": req.asset_id,
                            "attached_tweet_index": target_tweet,
                            **meta_updates,
                        }
                    )
                    campaign.media[idx] = updated
                    return updated

        appended = asset.model_copy(
            update={
                "attached_tweet_index": (
                    req.attached_tweet_index
                    if req.attached_tweet_index is not None
                    else asset.attached_tweet_index
                ),
                **meta_updates,
            }
        )
        campaign.media.append(appended)
        return appended

    def _ensure_on_demand_safety_allowance(self, campaign: CampaignDetail) -> None:
        """Grant a small per-thread allowance for on-demand safety when under global cap."""
        self._refresh_campaign_cost(campaign)
        global_spend, global_cap = self._global_spend_and_cap()
        if global_spend >= global_cap - _COST_EPSILON:
            return
        tracker_budget = self.cost_tracker.get_budget(campaign.thread_id)
        current_cap = (
            tracker_budget.cap_usd if tracker_budget is not None else campaign.config.budget_cap_usd
        )
        needed_cap = round(campaign.cost.total_usd + _ON_DEMAND_SAFETY_ALLOWANCE_USD, 6)
        if current_cap < needed_cap - _COST_EPSILON:
            new_cap = self._set_tracker_thread_cap(campaign.thread_id, needed_cap)
            campaign.config.budget_cap_usd = max(campaign.config.budget_cap_usd, new_cap)
            campaign.cost.cap_usd = campaign.config.budget_cap_usd

    async def _run_on_demand_safety(self, campaign: CampaignDetail) -> SafetyDetail:
        """Run fail-closed on-demand safety evaluation wrapped in ``activity_scope``."""
        self._ensure_on_demand_safety_allowance(campaign)
        with activity_scope(self._make_activity_callback(campaign), node="safety"):
            if self._safety_evaluator is not None:
                raw = await self._safety_evaluator(campaign)
                if isinstance(raw, SafetyDetail):
                    return raw
                parsed = _parse_safety(raw)
                return parsed or _fail_closed_safety_detail(
                    "Safety evaluator returned an unparseable result; failing closed."
                )
            return await run_default_on_demand_safety(
                campaign=campaign,
                cost_tracker=self.cost_tracker,
                gateway_factory=self._build_llm_gateway,
            )

    async def _ensure_safety_passed_for_approval(
        self,
        campaign: CampaignDetail,
        *,
        posts_changed: bool,
    ) -> None:
        """Ensure the campaign passed safety (running on-demand safety when required)."""
        needs_on_demand = campaign.safety is None or (
            not _safety_allows_publish(campaign.safety)
            and (posts_changed or self._safety_evaluator is not None)
        )
        if needs_on_demand:
            try:
                campaign.safety = await self._run_on_demand_safety(campaign)
            except BudgetExceededError as exc:
                self._refresh_campaign_cost(campaign)
                await self._persist_campaign(campaign)
                msg = f"Budget cap exceeded before safety verification: {exc}"
                raise CampaignBudgetError(msg) from exc

            campaign.last_completed_node = "safety"
            if self._refresh_campaign_cost(campaign):
                self._emit_cost_tick(campaign)
            self._emit_event(
                campaign,
                "state_update",
                node="safety",
                message=(
                    "On-demand safety check passed"
                    if _safety_allows_publish(campaign.safety)
                    else "On-demand safety check blocked draft"
                ),
                data={
                    "passed": campaign.safety.passed,
                    "risk_score": campaign.safety.risk_score,
                    "recommended_action": campaign.safety.recommended_action,
                },
            )
            await self._persist_campaign(campaign)

        if not _safety_allows_publish(campaign.safety):
            campaign.human_approved = False
            await self._persist_campaign(campaign)
            msg = "Draft failed safety checks and cannot be approved for publishing"
            raise CampaignConflictError(msg)

    def _sign_hmac(
        self,
        idempotency_key: str,
        *,
        thread_id: str,
        decision: str,
    ) -> str:
        """Sign an HMAC token bound to ``thread_id`` and ``decision``."""
        try:
            return self._generate_hmac(
                idempotency_key,
                thread_id=thread_id,
                decision=decision,
            )
        except TypeError:
            return self._generate_hmac(idempotency_key)

    def _check_hmac(
        self,
        idempotency_key: str,
        token: str | None,
        *,
        thread_id: str,
        decision: str,
    ) -> bool:
        """Verify an HMAC token bound to ``thread_id`` and ``decision``."""
        try:
            return self._verify_hmac(
                idempotency_key,
                token,
                thread_id=thread_id,
                decision=decision,
            )
        except TypeError:
            return self._verify_hmac(idempotency_key, token)

    async def _submit_revise_review(
        self,
        campaign: CampaignDetail,
        req: ReviewRequest,
    ) -> CampaignDetail:
        """Resume an active ``awaiting_review`` checkpoint with a revision request."""
        thread_id = campaign.thread_id
        if campaign.status != "awaiting_review":
            msg = (
                f"Campaign '{thread_id}' is not awaiting review for revision "
                f"(status={campaign.status})"
            )
            raise CampaignConflictError(msg)

        if req.edited_posts is not None:
            await self._patch_thread_unlocked(campaign, PatchThreadRequest(posts=req.edited_posts))

        idempotency_key = (
            campaign.interrupt.idempotency_key
            if campaign.interrupt is not None
            else f"{thread_id}:human:{len(campaign.draft_history)}"
        )
        hmac_token = self._sign_hmac(idempotency_key, thread_id=thread_id, decision="revise")
        feedback_text = req.feedback or "Please revise the draft based on review."
        decision_obj = _build_human_decision(
            approved=False,
            hmac_token=hmac_token,
            feedback_text=feedback_text,
            sentiment="revise",
            edited_posts=req.edited_posts,
        )
        campaign.human_approved = False
        campaign.status = "running"
        campaign.resumable = False
        campaign.interrupt = None
        campaign.active_node = "editor"
        campaign.live_thinking = ""
        self._thinking_node[thread_id] = "editor"
        self._emit_event(
            campaign,
            "state_update",
            node="human",
            message="Revision requested",
            data={"decision": "revise", "feedback": feedback_text},
        )
        await self._persist_campaign(campaign)
        await self._spawn_pipeline_task(thread_id, Command(resume=decision_obj))
        return campaign.model_copy(deep=True)

    async def _submit_approve_review(
        self,
        campaign: CampaignDetail,
        req: ReviewRequest,
    ) -> CampaignDetail:
        """Verify safety on demand (when missing/failed) and approve the X draft."""
        thread_id = campaign.thread_id
        if campaign.status not in _REVIEWABLE_STATUSES:
            msg = f"Campaign '{thread_id}' is not awaiting review (status={campaign.status})"
            raise CampaignConflictError(msg)
        if campaign.x_thread is None or not campaign.x_thread.posts:
            msg = f"Campaign '{thread_id}' has no generated X draft posts to approve"
            raise CampaignConflictError(msg)

        posts_changed = req.edited_posts is not None and list(req.edited_posts) != list(
            campaign.x_thread.posts
        )
        if req.edited_posts is not None:
            await self._patch_thread_unlocked(campaign, PatchThreadRequest(posts=req.edited_posts))

        await self._ensure_safety_passed_for_approval(campaign, posts_changed=posts_changed)

        idempotency_key = (
            campaign.interrupt.idempotency_key
            if campaign.interrupt is not None
            else f"{thread_id}:human:{len(campaign.draft_history)}"
        )
        hmac_token = self._sign_hmac(idempotency_key, thread_id=thread_id, decision="approve")
        has_human_interrupt = (
            campaign.status == "awaiting_review"
            and campaign.interrupt is not None
            and campaign.interrupt.kind == "human_review"
        )
        if has_human_interrupt:
            decision_obj = _build_human_decision(
                approved=True,
                hmac_token=hmac_token,
                feedback_text=None,
                sentiment="approve",
                edited_posts=req.edited_posts,
            )
            await self._resume_human_terminal(
                campaign,
                decision_obj,
                approved=True,
                note="Approved by reviewer",
            )
            return campaign.model_copy(deep=True)

        campaign.human_approved = True
        campaign.status = "approved"
        campaign.resumable = False
        campaign.error = None
        campaign.interrupt = None
        campaign.active_node = None
        campaign.last_completed_node = "human"
        self._emit_event(
            campaign,
            "state_update",
            node="human",
            message="Approved by reviewer (safety verified)",
            data={"decision": "approve", "human_approved": True, "status": "approved"},
        )
        self._record_activity(
            campaign,
            "activity",
            "Draft approved by reviewer (safety verified)",
            node="human",
            meta={"decision": "approve", "human_approved": True, "status": "approved"},
        )
        await self._persist_campaign(campaign)
        return campaign.model_copy(deep=True)

    async def _submit_reject_review(
        self,
        campaign: CampaignDetail,
        req: ReviewRequest,
    ) -> CampaignDetail:
        """Reject a draft from ``awaiting_review``, ``approved``, or paused states."""
        thread_id = campaign.thread_id
        if campaign.status not in _REVIEWABLE_STATUSES:
            msg = f"Campaign '{thread_id}' is not awaiting review (status={campaign.status})"
            raise CampaignConflictError(msg)

        if req.edited_posts is not None:
            await self._patch_thread_unlocked(campaign, PatchThreadRequest(posts=req.edited_posts))

        idempotency_key = (
            campaign.interrupt.idempotency_key
            if campaign.interrupt is not None
            else f"{thread_id}:human:{len(campaign.draft_history)}"
        )
        hmac_token = self._sign_hmac(idempotency_key, thread_id=thread_id, decision="reject")
        reject_text = req.feedback or "Rejected by reviewer"
        has_human_interrupt = (
            campaign.status == "awaiting_review"
            and campaign.interrupt is not None
            and campaign.interrupt.kind == "human_review"
        )
        if has_human_interrupt:
            decision_obj = _build_human_decision(
                approved=False,
                hmac_token=hmac_token,
                feedback_text=reject_text,
                sentiment="reject",
            )
            await self._resume_human_terminal(
                campaign,
                decision_obj,
                approved=False,
                note=reject_text,
            )
            return campaign.model_copy(deep=True)

        campaign.human_approved = False
        campaign.status = "failed"
        campaign.resumable = True
        campaign.active_node = None
        campaign.interrupt = None
        campaign.last_completed_node = "human"
        campaign.error = reject_text
        self._emit_event(
            campaign,
            "state_update",
            node="human",
            message=reject_text,
            data={"decision": "reject", "human_approved": False, "status": "failed"},
        )
        await self._persist_campaign(campaign)
        return campaign.model_copy(deep=True)

    async def submit_review(self, thread_id: str, req: ReviewRequest) -> CampaignDetail:
        """Process approve/revise/reject review decision with safety gate & HMAC signing."""
        await self._ensure_started()
        async with self._store.lock_for(thread_id):
            campaign = self._require_campaign(thread_id)
            if req.decision == "revise":
                return await self._submit_revise_review(campaign, req)
            if req.decision == "approve":
                return await self._submit_approve_review(campaign, req)
            return await self._submit_reject_review(campaign, req)

    async def verify_hmac_link(
        self,
        thread_id: str,
        decision: str,
        key: str,
        token: str,
    ) -> CampaignDetail:
        """Validate a decision-bound HMAC deep link without mutating campaign state."""
        await self._ensure_started()
        if not self._check_hmac(key, token, thread_id=thread_id, decision=decision):
            msg = "Invalid or tampered HMAC token"
            raise HmacVerificationError(msg)

        async with self._store.lock_for(thread_id):
            campaign = self._require_campaign(thread_id)
            if (
                campaign.interrupt is not None
                and campaign.interrupt.kind == "human_review"
                and campaign.interrupt.idempotency_key
                and not hmac.compare_digest(campaign.interrupt.idempotency_key, key)
            ):
                msg = "HMAC idempotency key does not match the active review checkpoint"
                raise HmacVerificationError(msg)
            return campaign.model_copy(deep=True)

    async def handle_hmac_decision(
        self,
        thread_id: str,
        decision: str,
        key: str,
        token: str,
    ) -> HmacDecisionResponse:
        """Verify an HMAC deep-link token, enforce status & safety gates, and resume checkpoint."""
        await self._ensure_started()
        if not self._check_hmac(key, token, thread_id=thread_id, decision=decision):
            msg = "Invalid or tampered HMAC token"
            raise HmacVerificationError(msg)

        async with self._store.lock_for(thread_id):
            campaign = self._require_campaign(thread_id)
            if campaign.status != "awaiting_review":
                msg = f"Campaign '{thread_id}' is not awaiting review (status={campaign.status})"
                raise CampaignConflictError(msg)

            if (
                campaign.interrupt is not None
                and campaign.interrupt.kind == "human_review"
                and campaign.interrupt.idempotency_key
                and not hmac.compare_digest(campaign.interrupt.idempotency_key, key)
            ):
                msg = "HMAC idempotency key does not match the active review checkpoint"
                raise HmacVerificationError(msg)

            if decision == "approve":
                if _safety_explicitly_failed(campaign.safety) or not _safety_allows_publish(
                    campaign.safety
                ):
                    msg = (
                        "Draft failed or has not passed safety checks and cannot be "
                        "approved via HMAC deep link"
                    )
                    raise CampaignConflictError(msg)

                decision_obj = _build_human_decision(
                    approved=True,
                    hmac_token=token,
                    sentiment="approve",
                )
                await self._resume_human_terminal(
                    campaign,
                    decision_obj,
                    approved=True,
                    note="Approved via signed HMAC link",
                )
                return HmacDecisionResponse(
                    thread_id=thread_id,
                    decision="approve",
                    status=campaign.status,
                    idempotency_key=key,
                )

            decision_obj = _build_human_decision(
                approved=False,
                hmac_token=token,
                feedback_text="Rejected via signed HMAC link",
                sentiment="reject",
            )
            await self._resume_human_terminal(
                campaign,
                decision_obj,
                approved=False,
                note="Rejected via signed HMAC link",
            )
            return HmacDecisionResponse(
                thread_id=thread_id,
                decision="reject",
                status=campaign.status,
                idempotency_key=key,
            )

    async def publish_campaign(
        self,
        thread_id: str,
        req: PublishCampaignRequest,
    ) -> CampaignDetail:
        """Publish (or Dry-Run verify) an approved, safety-passed X thread."""
        await self._ensure_started()
        async with self._store.lock_for(thread_id):
            campaign = self._require_campaign(thread_id)

            if _safety_explicitly_failed(campaign.safety):
                msg = "Campaign failed or has not passed safety checks; publishing blocked"
                raise CampaignConflictError(msg)

            if not campaign.human_approved:
                msg = "Campaign must be human-approved before publishing to X"
                raise CampaignConflictError(msg)

            if not _safety_allows_publish(campaign.safety):
                msg = "Campaign failed or has not passed safety checks; publishing blocked"
                raise CampaignConflictError(msg)

            if campaign.x_thread is None or not campaign.x_thread.posts:
                msg = "Campaign has no X posts to publish"
                raise CampaignValidationError(msg)
            for idx, post in enumerate(campaign.x_thread.posts):
                if not post.strip():
                    msg = f"Post #{idx + 1} is empty"
                    raise CampaignValidationError(msg)
                if len(post) > X_POST_CHAR_LIMIT:
                    msg = f"Post #{idx + 1} exceeds {X_POST_CHAR_LIMIT} chars ({len(post)})"
                    raise CampaignValidationError(msg)

            version = max(1, len(campaign.draft_history))
            idempotency_key = (
                f"{thread_id}:publisher.x:dry_run:{version}"
                if req.dry_run
                else f"{thread_id}:publisher.x:live"
            )

            if self._x_publish_fn is not None:
                receipt = await self._x_publish_fn(campaign, req.dry_run, idempotency_key)
            else:
                receipt = await self._default_publish_x(campaign, req.dry_run, idempotency_key)

            campaign.publish_receipt = receipt
            if not req.dry_run and receipt.status == "published":
                campaign.status = "published"
                campaign.active_node = None
                self._emit_event(
                    campaign,
                    "done",
                    node="publisher",
                    message="Published to X",
                    data={
                        "status": "published",
                        "url": receipt.url,
                        "tweet_urls": receipt.tweet_urls,
                    },
                )
            else:
                self._emit_event(
                    campaign,
                    "state_update",
                    node="publisher",
                    message=(
                        "X dry-run verification succeeded"
                        if req.dry_run
                        else f"X publish status: {receipt.status}"
                    ),
                    data={"receipt": receipt.model_dump(mode="json")},
                )
            await self._persist_campaign(campaign)
            return campaign.model_copy(deep=True)

    async def delete_campaign(self, thread_id: str) -> DeleteCampaignResponse:
        """Cancel any active task and remove campaign row, checkpoints, tools, and media."""
        await self._ensure_started()
        async with self._store.lock_for(thread_id):
            campaign = self._require_campaign(thread_id)

            task = self._tasks.pop(thread_id, None)
            if task is not None:
                task.cancel()
                with suppress(asyncio.CancelledError, Exception):
                    await task

            self._campaigns.pop(thread_id, None)
            self._graphs.pop(thread_id, None)
            await self._close_thread_tools(thread_id)
            self._stream_hub.drop_thread(thread_id)

            await self._store.delete_row(thread_id)
            await self._store.cleanup_checkpoints(
                self._checkpoints_db_path,
                self._checkpointer,
                thread_id,
            )
            await asyncio.to_thread(
                self._store.cleanup_campaign_media,
                campaign,
                list(self._campaigns.values()),
                self.drafts_dir,
            )
        self._store.drop_lock(thread_id)
        return DeleteCampaignResponse(deleted=True, thread_id=thread_id)

    # -----------------------------------------------------------------------
    # Internal pipeline runner & graph orchestration
    # -----------------------------------------------------------------------

    def _require_campaign(self, thread_id: str) -> CampaignDetail:
        """Look up a campaign in memory or raise ``CampaignNotFoundError``."""
        campaign = self._campaigns.get(thread_id)
        if campaign is None:
            msg = f"Campaign '{thread_id}' not found"
            raise CampaignNotFoundError(msg)
        return campaign

    async def _spawn_pipeline_task(self, thread_id: str, graph_input: object) -> None:
        """Cancel and await any prior task for ``thread_id``, then start the replacement task."""
        existing = self._tasks.get(thread_id)
        if existing is not None and not existing.done():
            existing.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await existing
        task = asyncio.create_task(
            self._run_pipeline_step(thread_id, graph_input),
            name=f"openxagent-campaign-{thread_id}",
        )
        self._tasks[thread_id] = task

    async def _resume_human_terminal(
        self,
        campaign: CampaignDetail,
        decision: HumanCheckpointDecision,
        *,
        approved: bool,
        note: str,
    ) -> None:
        """Resume a terminal human review decision (approve or reject) synchronously."""
        thread_id = campaign.thread_id
        campaign.human_approved = approved
        campaign.interrupt = None
        campaign.active_node = "human"

        graph = await self._get_or_create_graph(campaign)
        has_interrupt = await self._graph_has_pending_interrupt(graph, thread_id)
        if has_interrupt:
            await self._run_pipeline_step(thread_id, Command(resume=decision))
            if approved and campaign.status not in {"published", "capped", "failed"}:
                campaign.status = "approved"
                campaign.human_approved = True
            elif not approved and campaign.status != "capped":
                campaign.status = "failed"
                campaign.human_approved = False
                campaign.error = note
            await self._persist_campaign(campaign)
            return

        if approved:
            campaign.status = "approved"
            campaign.active_node = None
            self._emit_event(
                campaign,
                "state_update",
                node="human",
                message=note,
                data={"human_approved": True, "status": "approved"},
            )
        else:
            campaign.status = "failed"
            campaign.active_node = None
            campaign.error = note
            self._emit_event(
                campaign,
                "done",
                node="human",
                message=note,
                data={"human_approved": False, "status": "failed"},
            )
        await self._persist_campaign(campaign)

    async def _graph_has_pending_interrupt(
        self,
        graph: CompiledGraphProtocol | None,
        thread_id: str,
    ) -> bool:
        """Check whether LangGraph's checkpointer currently holds an interrupt for ``thread_id``."""
        if graph is None:
            return False
        try:
            snapshot = await graph.aget_state({"configurable": {"thread_id": thread_id}})
        except Exception:
            return False
        if getattr(snapshot, "next", None):
            return True
        return bool(extract_snapshot_interrupts(snapshot))

    async def _process_node_chunk(
        self,
        campaign: CampaignDetail,
        node_str: str,
        delta: object,
    ) -> None:
        """Apply one streamed node delta, recording ``node_end`` before routing ``node_start``."""
        campaign.active_node = node_str
        next_node: str | None = None
        if isinstance(delta, Mapping):
            next_node = apply_graph_delta(
                campaign,
                node_str,
                cast("Mapping[str, object]", delta),
            )
        if node_str != "supervisor":
            campaign.last_completed_node = node_str
        self._emit_event(
            campaign,
            "node_end",
            node=node_str,
            message=f"Completed {node_str}",
            data={
                "status": campaign.status,
                "last_completed_node": campaign.last_completed_node,
            },
        )
        if self._refresh_campaign_cost(campaign):
            self._emit_cost_tick(campaign)
        if next_node is not None and next_node != "end":
            campaign.active_node = next_node
            campaign.live_thinking = ""
            self._thinking_node[campaign.thread_id] = next_node
            self._emit_event(
                campaign,
                "node_start",
                node=next_node,
                message=f"Routing to {next_node}",
            )
        await self._persist_campaign(campaign)

    async def _run_pipeline_step(self, thread_id: str, graph_input: object) -> None:
        """Stream LangGraph node updates until completion, interrupt, budget cap, or error."""
        campaign = self._campaigns.get(thread_id)
        if campaign is None:
            return
        try:
            with activity_scope(
                self._make_activity_callback(campaign),
                node=campaign.active_node,
            ):
                graph = await self._get_or_create_graph(campaign)
                config: dict[str, object] = {"configurable": {"thread_id": thread_id}}
                interrupted = False
                pending_interrupt_chunk: object | None = None

                async for chunk in graph.astream(graph_input, config=config, stream_mode="updates"):
                    if "__interrupt__" in chunk:
                        pending_interrupt_chunk = chunk["__interrupt__"]
                        continue

                    for node_name, delta in chunk.items():
                        await self._process_node_chunk(campaign, str(node_name), delta)

                if pending_interrupt_chunk is not None:
                    interrupted = self._handle_interrupt_chunk(campaign, pending_interrupt_chunk)

                if not interrupted:
                    interrupted = await self._inspect_snapshot_interrupt(campaign, graph, config)

                if not interrupted:
                    self._finalize_completed_campaign(campaign)
                await self._persist_campaign(campaign)
        except asyncio.CancelledError:
            raise
        except BudgetExceededError as exc:
            campaign.status = "capped"
            campaign.resumable = True
            campaign.active_node = None
            campaign.error = str(exc)
            self._refresh_campaign_cost(campaign)
            self._stream_hub.emit_error(
                campaign,
                str(exc),
                data={"code": "budget.exceeded", "status": "capped"},
            )
            self._emit_event(campaign, "done", message="Campaign capped", data={"status": "capped"})
            await self._persist_campaign(campaign)
        except Exception as exc:
            logger.exception("campaign_pipeline_failed", thread_id=thread_id, error=str(exc))
            campaign.status = "failed"
            campaign.resumable = True
            campaign.active_node = None
            campaign.error = str(exc)
            self._stream_hub.emit_error(
                campaign,
                str(exc),
                data={"status": "failed"},
            )
            self._emit_event(campaign, "done", message="Campaign failed", data={"status": "failed"})
            await self._persist_campaign(campaign)

    def _handle_interrupt_chunk(self, campaign: CampaignDetail, raw_interrupts: object) -> bool:
        """Translate a LangGraph ``__interrupt__`` tuple into campaign interrupt state."""
        items = raw_interrupts if isinstance(raw_interrupts, tuple | list) else [raw_interrupts]
        if not items:
            return False
        first = items[0]
        raw_val = getattr(first, "value", first)
        payload = _to_plain_dict(raw_val) or {}

        raw_kind = str(payload.get("kind", ""))
        if raw_kind == "topic_selection" or "alternatives" in payload:
            kind: InterruptKind = "topic_selection"
            new_status: CampaignStatus = "awaiting_topic"
            raw_alts = payload.get("alternatives")
            if isinstance(raw_alts, list) and raw_alts:
                parsed_alts = [
                    item
                    for idx, alt in enumerate(raw_alts)
                    if (item := _parse_topic_item(alt, idx)) is not None
                ]
                if parsed_alts:
                    campaign.topic_alternatives = parsed_alts
        else:
            kind = "human_review"
            new_status = "awaiting_review"

        ikey = str(
            payload.get("idempotency_key")
            or f"{campaign.thread_id}:{kind}:{len(campaign.draft_history)}"
        )
        campaign.status = new_status
        campaign.resumable = new_status in RESUMABLE_STATUSES
        campaign.active_node = "topic_checkpoint" if kind == "topic_selection" else "human"
        campaign.interrupt = InterruptDetail(kind=kind, idempotency_key=ikey, payload=payload)
        self._emit_event(
            campaign,
            "interrupt",
            node=campaign.active_node,
            message=(
                "Awaiting topic angle selection"
                if kind == "topic_selection"
                else "Awaiting human review"
            ),
            data={"kind": kind, "idempotency_key": ikey, "status": new_status},
        )
        return True

    async def _inspect_snapshot_interrupt(
        self,
        campaign: CampaignDetail,
        graph: CompiledGraphProtocol,
        config: dict[str, object],
    ) -> bool:
        """Inspect ``aget_state`` for any pending interrupt not surfaced as a stream chunk."""
        try:
            snapshot = await graph.aget_state(config)
        except Exception:
            return False
        found = extract_snapshot_interrupts(snapshot)
        if found:
            return self._handle_interrupt_chunk(campaign, found)
        return False

    def _finalize_completed_campaign(self, campaign: CampaignDetail) -> None:
        """Set final campaign status and emit ``done`` when LangGraph finishes without interrupt."""
        campaign.active_node = None
        campaign.interrupt = None
        if campaign.publish_receipt is not None and campaign.publish_receipt.status == "published":
            campaign.status = "published"
        elif campaign.human_approved:
            campaign.status = "approved"
        elif campaign.status == "running":
            campaign.status = "awaiting_review" if campaign.x_thread is not None else "failed"
        campaign.resumable = campaign.status in RESUMABLE_STATUSES
        self._emit_event(
            campaign,
            "done",
            message=f"Pipeline finished ({campaign.status})",
            data={"status": campaign.status},
        )

    # -----------------------------------------------------------------------
    # Production wiring delegation (preserving internal hook signatures)
    # -----------------------------------------------------------------------

    async def _open_checkpointer(self) -> object:
        """Open the shared ``AsyncSqliteSaver`` checkpointer."""
        from openxagent.graph.checkpointer import (  # noqa: PLC0415
            create_async_sqlite_checkpointer,
        )

        self._checkpointer = await create_async_sqlite_checkpointer(self._checkpoints_db_path)
        return self._checkpointer

    async def _get_or_create_checkpointer(self) -> object:
        """Initialise the shared AsyncSqliteSaver checkpointer on demand without leaking."""
        if self._checkpointer is not None:
            return self._checkpointer
        if self._checkpointer_init_task is None or self._checkpointer_init_task.done():
            self._checkpointer_init_task = asyncio.create_task(self._open_checkpointer())
        self._checkpointer = await asyncio.shield(self._checkpointer_init_task)
        return self._checkpointer

    async def _get_or_create_graph(self, campaign: CampaignDetail) -> CompiledGraphProtocol:
        """Return or construct the compiled LangGraph for ``campaign.thread_id``."""
        cached = self._graphs.get(campaign.thread_id)
        if cached is not None:
            return cached

        checkpointer = await self._get_or_create_checkpointer()
        if self._graph_factory is not None:
            built = self._graph_factory(campaign.thread_id, campaign.config, checkpointer)
            graph = await built if inspect.isawaitable(built) else built
        else:
            graph = self._build_default_graph(campaign, checkpointer)
        self._graphs[campaign.thread_id] = graph
        return graph

    def _build_default_graph(
        self,
        campaign: CampaignDetail,
        checkpointer: object,
    ) -> CompiledGraphProtocol:
        """Wire the production X-only LangGraph pipeline and track closeable tools."""
        compiled, tools = build_studio_graph(
            campaign=campaign,
            checkpointer=checkpointer,
            cost_tracker=self.cost_tracker,
            drafts_dir=self.drafts_dir,
            chroma_path=self._chroma_path,
        )
        self._tool_registries[campaign.thread_id] = tools
        return compiled

    def _build_x_search_tool(self, tool_cls: type[object], thread_id: str) -> object:
        """Construct ``XSearchTool`` wired with Grok 4.7 settings and shared CostTracker."""
        return build_x_search_tool(tool_cls, cost_tracker=self.cost_tracker, thread_id=thread_id)

    def _build_supervisor(
        self,
        supervisor_cls: type[object],
        rule_engine: object,
        models_config: object,
        campaign: CampaignDetail,
    ) -> object:
        """Construct the Supervisor with shared CostTracker, thread_id, and campaign cap."""
        return build_supervisor(
            supervisor_cls,
            rule_engine,
            models_config,
            cost_tracker=self.cost_tracker,
            campaign=campaign,
        )

    def _build_llm_gateway(
        self,
        *,
        thread_id: str,
        provider: ProviderName,
        model_override: str | None,
        thinking_level: ThinkingLevel,
    ) -> LLMGateway:
        """Construct an ``LLMGateway`` wired with provider, model override, and thinking level."""
        return build_llm_gateway(
            cost_tracker=self.cost_tracker,
            thread_id=thread_id,
            provider=provider,
            model_override=model_override,
            thinking_level=thinking_level,
        )

    def _instantiate_media_adapter(
        self,
        *,
        mod_name: str,
        cls_name: str,
        provider: ProviderName,
        model_id: str,
        subdir: str,
        thread_id: str,
    ) -> object:
        """Import and instantiate an image or video provider adapter."""
        return instantiate_media_adapter(
            mod_name=mod_name,
            cls_name=cls_name,
            provider=provider,
            model_id=model_id,
            subdir=subdir,
            thread_id=thread_id,
            cost_tracker=self.cost_tracker,
            drafts_dir=self.drafts_dir,
        )

    async def _default_polish(
        self,
        campaign: CampaignDetail,
        posts: list[str],
        req: PolishRequest,
    ) -> list[str]:
        """Invoke the campaign's reasoning model via LLMGateway to polish an X thread."""
        return await run_default_polish(
            campaign=campaign,
            posts=posts,
            req=req,
            cost_tracker=self.cost_tracker,
            activity_cb=self._make_activity_callback(campaign),
            gateway_factory=self._build_llm_gateway,
        )

    async def _default_generate_image(
        self,
        campaign: CampaignDetail,
        req: RegenerateMediaRequest,
    ) -> MediaAssetItem:
        """Invoke ``OpenRouterImageAdapter`` or ``GeminiImageAdapter`` (Nano Banana 3)."""
        return await run_default_generate_image(
            campaign=campaign,
            req=req,
            cost_tracker=self.cost_tracker,
            drafts_dir=self.drafts_dir,
            activity_cb=self._make_activity_callback(campaign),
            adapter_factory=self._instantiate_media_adapter,
        )

    async def _default_generate_video(
        self,
        campaign: CampaignDetail,
        req: RegenerateMediaRequest,
    ) -> MediaAssetItem:
        """Invoke ``OpenRouterVideoAdapter`` or ``GeminiVideoAdapter`` (Omni 1.2 Flash)."""
        return await run_default_generate_video(
            campaign=campaign,
            req=req,
            cost_tracker=self.cost_tracker,
            drafts_dir=self.drafts_dir,
            activity_cb=self._make_activity_callback(campaign),
            adapter_factory=self._instantiate_media_adapter,
        )

    async def _default_publish_x(
        self,
        campaign: CampaignDetail,
        dry_run: bool,
        idempotency_key: str,
    ) -> PublishReceiptItem:
        """Invoke real ``XPublisher`` + ``SideEffectLedger``."""
        return await run_default_publish_x(
            campaign=campaign,
            dry_run=dry_run,
            idempotency_key=idempotency_key,
            drafts_dir=self.drafts_dir,
            token_store=self._x_token_store,
            http_client=self._x_http_client,
            activity_cb=self._make_activity_callback(campaign),
            receipt_parser=_parse_publish_receipt,
        )

    @staticmethod
    def _media_config_from_campaign(campaign: CampaignDetail) -> dict[str, object]:
        """Extract all image and video generation parameters from ``campaign.config``."""
        return media_config_from_campaign(campaign)
