"""Production backend wiring for LangGraph, LLMGateway, media adapters, safety, and X publish."""

from __future__ import annotations

from contextlib import suppress
from functools import partial
import importlib
import inspect
import json
import re
from typing import TYPE_CHECKING, cast
from uuid import uuid4

import structlog

from openxagent._paths import resolve_config_dir, resolve_prompts_dir
from openxagent.config.models import CostConfig
from openxagent.models.activity import ActivityEvent, activity_scope
from openxagent.models.publisher import PublishReceipt, PublishRequest
from openxagent.models.tools import ImageGenInput, PublisherInput
from openxagent.observability.cost import CostTracker
from openxagent.settings import (
    get_settings,
    resolve_gemini_api_key,
    resolve_openrouter_api_key,
)
from openxagent.tools.publishing.x_oauth import XTokenStore, has_x_write_credentials
from openxagent.web.errors import (
    CampaignValidationError,
    CompiledGraphProtocol,
    MediaGenerationError,
    PublishExecutionError,
)
from openxagent.web.projections import (
    _build_safety_output_for_publish,
    _build_visual_output_for_publish,
    _build_writer_output_for_publish,
    _fail_closed_safety_detail,
    _parse_media_assets,
    _parse_publish_receipt,
    _parse_safety,
    media_config_from_campaign,
)
from openxagent.web.schemas import (
    DEFAULT_GROK_X_SEARCH_MODEL,
    DEFAULT_VIDEO_DURATION_S,
    X_POST_CHAR_LIMIT,
    CampaignDetail,
    MediaAssetItem,
    PolishRequest,
    ProviderName,
    PublishReceiptItem,
    RegenerateMediaRequest,
    SafetyDetail,
    ThinkingLevel,
    default_models_for_provider,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable
    from pathlib import Path

    import httpx

    from openxagent.graph.state import GraphState
    from openxagent.llm.gateway import LLMGateway
    from openxagent.tools.registry import ToolRegistry

logger = structlog.get_logger(__name__)


def resolve_provider_api_key(provider: ProviderName) -> str | None:
    """Return the configured API key for ``provider`` without logging secrets."""
    return resolve_gemini_api_key() if provider == "gemini" else resolve_openrouter_api_key()


def default_env_status() -> tuple[bool, bool, bool]:
    """Detect OpenRouter, Direct Gemini, and X write credentials without reading secrets."""
    openrouter_ok = resolve_openrouter_api_key() is not None
    gemini_ok = resolve_gemini_api_key() is not None
    x_ok = has_x_write_credentials()
    return openrouter_ok, gemini_ok, x_ok


def unpack_env_status(
    raw: tuple[bool, bool] | tuple[bool, bool, bool],
) -> tuple[bool, bool, bool]:
    """Normalize 2-tuple ``(openrouter, x)`` or 3-tuple ``(openrouter, gemini, x)``."""
    if len(raw) == 2:  # noqa: PLR2004
        openrouter_ok, x_ok = raw
        return openrouter_ok, False, x_ok
    return raw


def build_default_cost_tracker(db_path: Path | None, global_cap_usd: float) -> CostTracker:
    """Create a persistent ``CostTracker`` backed by *db_path* (or in-memory if ``None``)."""
    cost_cfg = CostConfig(
        per_run_cap_usd=global_cap_usd,
        warn_pct=0.80,
        expected_per_run_min_usd=0.05,
        expected_per_run_max_usd=global_cap_usd,
    )
    return CostTracker(config=cost_cfg, db_path=db_path, global_cap_usd=global_cap_usd)


def check_tracker_budget(
    tracker: CostTracker,
    thread_id: str,
    estimated_usd: float = 0.0,
) -> None:
    """Invoke ``tracker.check_budget`` with ``estimated_usd`` when supported."""
    try:
        tracker.check_budget(thread_id, estimated_usd=estimated_usd)
    except TypeError:
        tracker.check_budget(thread_id)


def build_llm_gateway(
    *,
    cost_tracker: CostTracker,
    thread_id: str,
    provider: ProviderName,
    model_override: str | None,
    thinking_level: ThinkingLevel,
) -> LLMGateway:
    """Construct an ``LLMGateway`` wired with provider, model override, and thinking level."""
    from openxagent.llm.gateway import LLMGateway  # noqa: PLC0415

    api_key = resolve_provider_api_key(provider)
    gateway = LLMGateway(
        cost_tracker=cost_tracker,
        thread_id=thread_id,
        provider=provider,
        model_override=model_override or None,
        thinking_level=thinking_level,
        api_key=api_key,
    )
    gateway.cost_tracker = cost_tracker
    gateway.thread_id = thread_id
    return gateway


def build_x_search_tool(
    tool_cls: type[object],
    *,
    cost_tracker: CostTracker,
    thread_id: str,
) -> object:
    """Construct ``XSearchTool`` wired with Grok 4.7 settings and shared CostTracker."""
    x_backend = "auto"
    grok_model = DEFAULT_GROK_X_SEARCH_MODEL
    with suppress(Exception):
        settings = get_settings()
        x_backend = settings.x_search_backend
        grok_model = settings.grok_x_search_model or DEFAULT_GROK_X_SEARCH_MODEL
    return tool_cls(  # type: ignore[call-arg]
        cost_tracker=cost_tracker,
        thread_id=thread_id,
        backend=x_backend,
        grok_model=grok_model,
        openrouter_api_key=resolve_openrouter_api_key(),
    )


def build_supervisor(
    supervisor_cls: type[object],
    rule_engine: object,
    models_config: object,
    *,
    cost_tracker: CostTracker,
    campaign: CampaignDetail,
) -> object:
    """Construct the Supervisor with shared CostTracker, thread_id, and campaign cap."""
    return supervisor_cls(  # type: ignore[call-arg]
        rule_engine=rule_engine,
        gateway=None,
        cost_tracker=cost_tracker,
        thread_id=campaign.thread_id,
        cost_cap_usd=campaign.config.budget_cap_usd,
        models_config=models_config,
    )


def _register_media_tools(
    tools: ToolRegistry,
    *,
    campaign: CampaignDetail,
    cost_tracker: CostTracker,
    drafts_dir: Path,
) -> None:
    """Register OpenRouter and Direct Gemini image & video adapters on ``ToolRegistry``."""
    from openxagent.tools.images.gemini_image import GeminiImageAdapter  # noqa: PLC0415
    from openxagent.tools.images.openrouter_image import OpenRouterImageAdapter  # noqa: PLC0415
    from openxagent.tools.videos.gemini_video import GeminiVideoAdapter  # noqa: PLC0415
    from openxagent.tools.videos.openrouter_video import OpenRouterVideoAdapter  # noqa: PLC0415

    adapters: tuple[tuple[type[object], str, ProviderName, str], ...] = (
        (OpenRouterImageAdapter, "images", "openrouter", campaign.image_model),
        (OpenRouterVideoAdapter, "videos", "openrouter", campaign.video_model),
        (GeminiImageAdapter, "images", "gemini", campaign.image_model),
        (GeminiVideoAdapter, "videos", "gemini", campaign.video_model),
    )
    for adapter_cls, subdir, adapter_provider, chosen_model in adapters:
        try:
            kwargs: dict[str, object] = {
                "api_key": resolve_provider_api_key(adapter_provider),
                "cost_tracker": cost_tracker,
                "thread_id": campaign.thread_id,
                "output_dir": drafts_dir / subdir,
            }
            if chosen_model and campaign.provider == adapter_provider:
                kwargs["model"] = chosen_model
            tools.register(adapter_cls(**kwargs))  # type: ignore[arg-type]
        except Exception:
            logger.debug("media_adapter_not_registered", adapter=adapter_cls.__name__)


def build_studio_graph(
    *,
    campaign: CampaignDetail,
    checkpointer: object,
    cost_tracker: CostTracker,
    drafts_dir: Path,
    chroma_path: Path | None,
) -> tuple[CompiledGraphProtocol, ToolRegistry]:
    """Wire the production X-only LangGraph pipeline with persistent Chroma & CostTracker."""
    from openxagent.agents import (  # noqa: PLC0415
        Critic,
        Editor,
        Publisher,
        Researcher,
        SafetyAgent,
        Scout,
        Supervisor,
        TopicSelector,
        VisualArtist,
        Writer,
    )
    from openxagent.agents._rule_engine import _RuleEngine  # noqa: PLC0415
    from openxagent.config.loader import get_config  # noqa: PLC0415
    from openxagent.config.models import ModelsConfig  # noqa: PLC0415
    from openxagent.graph.builder import build_graph  # noqa: PLC0415
    import openxagent.graph.interrupts as intr_mod  # noqa: PLC0415
    from openxagent.llm.prompts import PromptLoader  # noqa: PLC0415
    from openxagent.memory.chroma_store import ChromaStore  # noqa: PLC0415
    from openxagent.safety.injection_guard import InjectionGuard  # noqa: PLC0415
    from openxagent.tools.notifications import ChannelRegistry  # noqa: PLC0415
    from openxagent.tools.registry import ToolRegistry  # noqa: PLC0415
    from openxagent.tools.search.x_search import XSearchTool  # noqa: PLC0415

    gateway = build_llm_gateway(
        cost_tracker=cost_tracker,
        thread_id=campaign.thread_id,
        provider=campaign.provider,
        model_override=campaign.reasoning_model,
        thinking_level=campaign.thinking_level,
    )
    prompt_loader = PromptLoader(
        root=resolve_prompts_dir("v1.0"),
        lockfile=resolve_config_dir() / "prompts.lock.yaml",
    )
    guard = InjectionGuard()

    persist_dir: str | None = None
    if chroma_path is not None and str(chroma_path) != ":memory:":
        chroma_path.mkdir(parents=True, exist_ok=True)
        persist_dir = str(chroma_path)
    memory = ChromaStore(persist_directory=persist_dir)

    tools = ToolRegistry()
    with suppress(Exception):
        tools.register(
            build_x_search_tool(
                XSearchTool,
                cost_tracker=cost_tracker,
                thread_id=campaign.thread_id,
            )  # type: ignore[arg-type]
        )
    _register_media_tools(
        tools,
        campaign=campaign,
        cost_tracker=cost_tracker,
        drafts_dir=drafts_dir,
    )

    cfg = get_config("models")
    models_config = cfg if isinstance(cfg, ModelsConfig) else None
    rule_engine = _RuleEngine(resolve_config_dir() / "routing-v1.0.yaml")
    supervisor = build_supervisor(
        Supervisor,
        rule_engine,
        models_config,
        cost_tracker=cost_tracker,
        campaign=campaign,
    )

    compiled = build_graph(
        supervisor=supervisor,  # type: ignore[arg-type]
        scout=Scout(
            gateway=gateway,
            injection_guard=guard,
            tool_registry=tools,
            prompt_loader=prompt_loader,
            models_config=models_config,
        ),
        topic_selector=TopicSelector(
            gateway=gateway,
            prompt_loader=prompt_loader,
            models_config=models_config,
        ),
        researcher=Researcher(
            gateway=gateway,
            memory_store=memory,
            tool_registry=tools,
            prompt_loader=prompt_loader,
            injection_guard=guard,
            models_config=models_config,
        ),
        writer=Writer(
            gateway=gateway,
            memory_store=memory,
            prompt_loader=prompt_loader,
            injection_guard=guard,
            models_config=models_config,
        ),
        visual_artist=VisualArtist(
            gateway=gateway,
            memory_store=memory,
            tool_registry=tools,
            prompt_loader=prompt_loader,
            injection_guard=guard,
            models_config=models_config,
            media_config=media_config_from_campaign(campaign),
        ),
        editor=Editor(
            gateway=gateway,
            prompt_loader=prompt_loader,
            injection_guard=guard,
            models_config=models_config,
        ),
        critic=Critic(
            gateway=gateway,
            prompt_loader=prompt_loader,
            models_config=models_config,
        ),
        safety=SafetyAgent(
            gateway=gateway,
            prompt_loader=prompt_loader,
            injection_guard=guard,
            memory_store=memory,
            models_config=models_config,
        ),
        publisher=Publisher(
            prompt_loader=prompt_loader,
            models_config=models_config,
            thread_id=campaign.thread_id,
        ),
        guard=guard,
        topic_checkpoint_fn=intr_mod.topic_checkpoint,
        human_checkpoint_fn=partial(
            intr_mod.human_checkpoint,
            channel_registry=ChannelRegistry([]),
            platform="x",
        ),
        checkpointer=checkpointer,  # type: ignore[arg-type]
    )
    return cast("CompiledGraphProtocol", compiled), tools


async def run_default_on_demand_safety(
    *,
    campaign: CampaignDetail,
    cost_tracker: CostTracker,
    gateway_factory: Callable[..., LLMGateway] | None = None,
) -> SafetyDetail:
    """Execute real ``SafetyAgent`` with a low-thinking gateway for pre-publish checks."""
    from openxagent.agents.safety import SafetyAgent  # noqa: PLC0415
    from openxagent.config.loader import get_config  # noqa: PLC0415
    from openxagent.config.models import ModelsConfig  # noqa: PLC0415
    from openxagent.llm.prompts import PromptLoader  # noqa: PLC0415
    from openxagent.safety.injection_guard import InjectionGuard  # noqa: PLC0415

    if gateway_factory is not None:
        gateway = gateway_factory(
            thread_id=campaign.thread_id,
            provider=campaign.provider,
            model_override=campaign.reasoning_model,
            thinking_level="low",
        )
    else:
        gateway = build_llm_gateway(
            cost_tracker=cost_tracker,
            thread_id=campaign.thread_id,
            provider=campaign.provider,
            model_override=campaign.reasoning_model,
            thinking_level="low",
        )
    prompt_loader = PromptLoader(
        root=resolve_prompts_dir("v1.0"),
        lockfile=resolve_config_dir() / "prompts.lock.yaml",
    )
    guard = InjectionGuard()
    cfg = get_config("models")
    models_config = cfg if isinstance(cfg, ModelsConfig) else None
    agent = SafetyAgent(
        gateway=gateway,
        prompt_loader=prompt_loader,
        injection_guard=guard,
        models_config=models_config,
    )
    writer_output = _build_writer_output_for_publish(campaign)
    state = cast(
        "GraphState",
        {
            "thread_id": campaign.thread_id,
            "current_draft": writer_output,
            "iteration_count": {"safety": 0},
        },
    )
    result = await agent(state)
    parsed = _parse_safety(result.get("safety_report"))
    return parsed or _fail_closed_safety_detail(
        "SafetyAgent returned an unparseable report; failing closed."
    )


async def run_default_polish(
    *,
    campaign: CampaignDetail,
    posts: list[str],
    req: PolishRequest,
    cost_tracker: CostTracker,
    activity_cb: Callable[[ActivityEvent], None],
    gateway_factory: Callable[..., LLMGateway] | None = None,
) -> list[str]:
    """Invoke the campaign's reasoning model via ``LLMGateway`` to polish an X thread."""
    from openxagent.llm._gateway_types import LLMRequest  # noqa: PLC0415

    provider = req.provider or campaign.provider
    def_reasoning, _, _ = default_models_for_provider(provider)
    model_id = (req.reasoning_model or "").strip() or campaign.reasoning_model or def_reasoning
    thinking_level: ThinkingLevel = req.thinking_level or campaign.thinking_level
    tweet_index = req.tweet_index

    if gateway_factory is not None:
        gateway = gateway_factory(
            thread_id=campaign.thread_id,
            provider=provider,
            model_override=model_id,
            thinking_level=thinking_level,
        )
    else:
        gateway = build_llm_gateway(
            cost_tracker=cost_tracker,
            thread_id=campaign.thread_id,
            provider=provider,
            model_override=model_id,
            thinking_level=thinking_level,
        )

    if tweet_index is not None:
        system_prompt = (
            "You are an expert X (Twitter) copy editor. Rewrite ONLY the target tweet "
            f"so it is <= {X_POST_CHAR_LIMIT} characters, crisp, and follows the user's "
            'instruction. Respond ONLY with JSON: {"post": "<rewritten tweet>"}.'
        )
        user_prompt = (
            f"Instruction: {req.instruction}\n"
            f"Target tweet index: {tweet_index}\n"
            f"Full thread JSON: {json.dumps(posts)}"
        )
    else:
        system_prompt = (
            "You are an expert X (Twitter) copy editor. Polish the entire X thread per the "
            f"user's instruction. Keep every post <= {X_POST_CHAR_LIMIT} characters. "
            'Respond ONLY with JSON: {"posts": ["tweet 1", "tweet 2", ...]}.'
        )
        user_prompt = f"Instruction: {req.instruction}\nThread JSON: {json.dumps(posts)}"

    llm_req = LLMRequest(
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        model_id=model_id,
        temperature=0.4,
        max_tokens=4096,
        tags=["web_polish"],
        provider=provider,
        reasoning_effort=thinking_level,
    )
    with activity_scope(activity_cb, node="editor"):
        response = await gateway.complete(llm_req)

    raw_content = response.content
    if isinstance(raw_content, dict):
        parsed: object = raw_content
    else:
        text = str(raw_content).strip()
        match = re.search(r"\{.*\}", text, flags=re.DOTALL)
        parsed = json.loads(match.group(0) if match else text)

    if not isinstance(parsed, dict):
        msg = "Polish model did not return a JSON object"
        raise CampaignValidationError(msg)

    if tweet_index is not None:
        new_tweet = str(parsed.get("post", "")).strip()
        if not new_tweet:
            msg = "Polish model returned an empty tweet"
            raise CampaignValidationError(msg)
        updated = list(posts)
        updated[tweet_index] = new_tweet[:X_POST_CHAR_LIMIT]
        return updated

    raw_posts = parsed.get("posts")
    if not isinstance(raw_posts, list) or not raw_posts:
        msg = "Polish model did not return a non-empty 'posts' list"
        raise CampaignValidationError(msg)
    return [str(p).strip()[:X_POST_CHAR_LIMIT] for p in raw_posts if str(p).strip()]


def _instantiate_adapter_compat(
    adapter_cls: type[object],
    *,
    provider: ProviderName,
    model_id: str,
    cost_tracker: CostTracker,
    thread_id: str,
    output_dir: Path,
) -> object:
    """Instantiate a media adapter (supports both real adapters and minimal test fakes)."""
    init_params = inspect.signature(adapter_cls.__init__).parameters
    accepts_any = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in init_params.values())
    all_kwargs: dict[str, object] = {
        "api_key": resolve_provider_api_key(provider),
        "model": model_id,
        "cost_tracker": cost_tracker,
        "thread_id": thread_id,
        "output_dir": output_dir,
    }
    filtered = {
        k: v
        for k, v in all_kwargs.items()
        if (accepts_any or k in init_params) and (k != "model" or bool(v))
    }
    return adapter_cls(**filtered)


def instantiate_media_adapter(
    *,
    mod_name: str,
    cls_name: str,
    provider: ProviderName,
    model_id: str,
    subdir: str,
    thread_id: str,
    cost_tracker: CostTracker,
    drafts_dir: Path,
) -> object:
    """Import and instantiate an image or video provider adapter."""
    module = importlib.import_module(mod_name)
    adapter_cls = cast("type[object]", getattr(module, cls_name))
    return _instantiate_adapter_compat(
        adapter_cls,
        provider=provider,
        model_id=model_id,
        cost_tracker=cost_tracker,
        thread_id=thread_id,
        output_dir=drafts_dir / subdir,
    )


async def run_default_generate_image(
    *,
    campaign: CampaignDetail,
    req: RegenerateMediaRequest,
    cost_tracker: CostTracker,
    drafts_dir: Path,
    activity_cb: Callable[[ActivityEvent], None],
    adapter_factory: Callable[..., object] | None = None,
) -> MediaAssetItem:
    """Invoke ``OpenRouterImageAdapter`` or ``GeminiImageAdapter`` (Nano Banana 3)."""
    thread_id = campaign.thread_id
    cfg = campaign.config
    provider = req.provider or campaign.provider
    _, def_image, _ = default_models_for_provider(provider)
    model_id = (req.model or req.image_model or "").strip() or campaign.image_model or def_image
    aspect_ratio = (
        req.image_aspect_ratio
        or (req.aspect_ratio if "aspect_ratio" in req.model_fields_set else None)
        or cfg.image_aspect_ratio
    )
    resolution = req.image_resolution or req.resolution or cfg.image_resolution
    background = req.image_background or req.background or cfg.image_background
    output_format = req.image_output_format or req.output_format or cfg.image_output_format
    output_quality = (
        req.image_output_quality
        if req.image_output_quality is not None
        else (req.output_quality if req.output_quality is not None else cfg.image_output_quality)
    )
    style_preset = req.image_style_preset or req.style_preset or req.style or cfg.image_style_preset
    negative_prompt = req.image_negative_prompt or req.negative_prompt or cfg.image_negative_prompt
    seed = (
        req.image_seed
        if req.image_seed is not None
        else (req.seed if req.seed is not None else cfg.image_seed)
    )

    mod_name, cls_name = (
        ("openxagent.tools.images.gemini_image", "GeminiImageAdapter")
        if provider == "gemini"
        else ("openxagent.tools.images.openrouter_image", "OpenRouterImageAdapter")
    )
    if adapter_factory is not None:
        adapter = adapter_factory(
            mod_name=mod_name,
            cls_name=cls_name,
            provider=provider,
            model_id=model_id,
            subdir="images",
            thread_id=thread_id,
        )
    else:
        adapter = instantiate_media_adapter(
            mod_name=mod_name,
            cls_name=cls_name,
            provider=provider,
            model_id=model_id,
            subdir="images",
            thread_id=thread_id,
            cost_tracker=cost_tracker,
            drafts_dir=drafts_dir,
        )
    prompt = f"{req.prompt}. Visual style: {req.style}." if req.style else req.prompt
    gen_fn = getattr(adapter, "generate_image", None)
    with activity_scope(activity_cb, node="visual"):
        if callable(gen_fn):
            gen_params = inspect.signature(gen_fn).parameters
            optional_kwargs: tuple[tuple[str, object], ...] = (
                ("aspect_ratio", aspect_ratio),
                ("resolution", resolution),
                ("background", background),
                ("output_format", output_format),
                ("output_quality", output_quality),
                ("style_preset", style_preset if not req.style else None),
                ("negative_prompt", negative_prompt),
                ("seed", seed),
                ("thread_id", thread_id),
            )
            gen_kwargs: dict[str, object] = {
                "prompt": prompt,
                **{k: v for k, v in optional_kwargs if k in gen_params},
            }
            if "style_keywords" in gen_params and style_preset:
                gen_kwargs["style_keywords"] = [style_preset]
            asset_obj = await cast("Awaitable[object]", gen_fn(**gen_kwargs))
        else:
            payload = ImageGenInput.model_validate(
                {
                    "prompt": prompt,
                    "kind": "image",
                    "aspect_ratio": aspect_ratio,
                    "resolution": resolution,
                    "background": background,
                    "output_format": output_format,
                    "output_quality": output_quality,
                    "style_preset": style_preset if not req.style else None,
                    "negative_prompt": negative_prompt,
                    "seed": seed,
                    "style_keywords": [style_preset] if style_preset else [],
                }
            )
            call_adapter = cast("Callable[..., Awaitable[object]]", adapter)
            env = await call_adapter(payload, idempotency_key=f"{thread_id}:img:{uuid4().hex[:8]}")
            if not getattr(env, "ok", False) or getattr(env, "value", None) is None:
                err_obj = getattr(env, "error", None)
                err_msg = getattr(err_obj, "message", None) or "Image generation failed"
                raise MediaGenerationError(str(err_msg))
            asset_obj = getattr(env.value, "asset", None)  # type: ignore[attr-defined]

    parsed = _parse_media_assets([asset_obj])
    if not parsed:
        msg = f"{cls_name} returned an unparseable asset"
        raise MediaGenerationError(msg)
    return parsed[0]


async def run_default_generate_video(
    *,
    campaign: CampaignDetail,
    req: RegenerateMediaRequest,
    cost_tracker: CostTracker,
    drafts_dir: Path,
    activity_cb: Callable[[ActivityEvent], None],
    adapter_factory: Callable[..., object] | None = None,
) -> MediaAssetItem:
    """Invoke ``OpenRouterVideoAdapter`` or ``GeminiVideoAdapter`` (Omni 1.2 Flash)."""
    thread_id = campaign.thread_id
    cfg = campaign.config
    provider = req.provider or campaign.provider
    _, _, def_video = default_models_for_provider(provider)
    model_id = (req.model or req.video_model or "").strip() or campaign.video_model or def_video
    resolution = req.video_resolution or req.resolution or cfg.video_resolution
    aspect_ratio = (
        req.video_aspect_ratio
        or (req.aspect_ratio if "aspect_ratio" in req.model_fields_set else None)
        or cfg.video_aspect_ratio
    )
    duration_s = (
        req.video_duration_s
        if req.video_duration_s is not None
        else (
            req.duration_s
            if req.duration_s is not None
            else (cfg.video_duration_s or DEFAULT_VIDEO_DURATION_S)
        )
    )
    generate_audio = (
        req.video_generate_audio
        if req.video_generate_audio is not None
        else (req.generate_audio if req.generate_audio is not None else cfg.video_generate_audio)
    )
    audio_prompt = req.video_audio_prompt or req.audio_prompt or cfg.video_audio_prompt
    fps = (
        req.video_fps
        if req.video_fps is not None
        else (req.fps if req.fps is not None else cfg.video_fps)
    )
    camera_motion = req.video_camera_motion or req.camera_motion or cfg.video_camera_motion
    negative_prompt = req.video_negative_prompt or req.negative_prompt or cfg.video_negative_prompt
    seed = (
        req.video_seed
        if req.video_seed is not None
        else (req.seed if req.seed is not None else cfg.video_seed)
    )

    mod_name, cls_name = (
        ("openxagent.tools.videos.gemini_video", "GeminiVideoAdapter")
        if provider == "gemini"
        else ("openxagent.tools.videos.openrouter_video", "OpenRouterVideoAdapter")
    )
    if adapter_factory is not None:
        adapter = adapter_factory(
            mod_name=mod_name,
            cls_name=cls_name,
            provider=provider,
            model_id=model_id,
            subdir="videos",
            thread_id=thread_id,
        )
    else:
        adapter = instantiate_media_adapter(
            mod_name=mod_name,
            cls_name=cls_name,
            provider=provider,
            model_id=model_id,
            subdir="videos",
            thread_id=thread_id,
            cost_tracker=cost_tracker,
            drafts_dir=drafts_dir,
        )
    prompt = f"{req.prompt}. Visual style: {req.style}." if req.style else req.prompt
    gen_fn = getattr(adapter, "generate_video", None)
    with activity_scope(activity_cb, node="visual"):
        if callable(gen_fn):
            gen_params = inspect.signature(gen_fn).parameters
            optional_kwargs: tuple[tuple[str, object], ...] = (
                ("duration_s", duration_s),
                ("resolution", resolution),
                ("aspect_ratio", aspect_ratio),
                ("generate_audio", generate_audio),
                ("audio_prompt", audio_prompt),
                ("fps", fps),
                ("camera_motion", camera_motion),
                ("negative_prompt", negative_prompt),
                ("seed", seed),
                ("person_generation", req.person_generation),
                ("thread_id", thread_id),
            )
            gen_kwargs: dict[str, object] = {
                "prompt": prompt,
                **{k: v for k, v in optional_kwargs if k in gen_params},
            }
            if "style_keywords" in gen_params and req.style:
                gen_kwargs["style_keywords"] = [req.style]
            asset_obj = await cast("Awaitable[object]", gen_fn(**gen_kwargs))
        else:
            payload = ImageGenInput.model_validate(
                {
                    "prompt": prompt,
                    "kind": "video",
                    "aspect_ratio": aspect_ratio,
                    "duration_s": float(duration_s),
                    "resolution": resolution,
                    "generate_audio": generate_audio,
                    "audio_prompt": audio_prompt,
                    "fps": fps,
                    "camera_motion": camera_motion,
                    "negative_prompt": negative_prompt,
                    "seed": seed,
                    "person_generation": req.person_generation,
                    "style_keywords": [req.style] if req.style else [],
                }
            )
            call_adapter = cast("Callable[..., Awaitable[object]]", adapter)
            env = await call_adapter(payload, idempotency_key=f"{thread_id}:vid:{uuid4().hex[:8]}")
            if not getattr(env, "ok", False) or getattr(env, "value", None) is None:
                err_obj = getattr(env, "error", None)
                err_msg = getattr(err_obj, "message", None) or "Video generation failed"
                raise MediaGenerationError(str(err_msg))
            asset_obj = getattr(env.value, "asset", None)  # type: ignore[attr-defined]

    parsed = _parse_media_assets([asset_obj])
    if not parsed:
        msg = f"{cls_name} returned an unparseable asset"
        raise MediaGenerationError(msg)
    return parsed[0]


async def run_default_publish_x(
    *,
    campaign: CampaignDetail,
    dry_run: bool,
    idempotency_key: str,
    drafts_dir: Path,
    token_store: XTokenStore,
    http_client: httpx.AsyncClient | None,
    activity_cb: Callable[[ActivityEvent], None],
    receipt_parser: Callable[..., PublishReceiptItem | None] = _parse_publish_receipt,
) -> PublishReceiptItem:
    """Invoke ``XPublisher`` + ``SideEffectLedger`` for dry-run or live X publishing."""
    import openxagent.tools.publishing.x as x_mod  # noqa: PLC0415

    x_pub_cls = x_mod.XPublisher
    creds_err_cls = getattr(x_mod, "CredentialsMissingError", None)

    writer_output = _build_writer_output_for_publish(campaign)
    assert campaign.safety is not None  # noqa: S101 — verified by caller gate
    safety_output = _build_safety_output_for_publish(campaign.safety)
    visual_output = _build_visual_output_for_publish(campaign.media, drafts_dir)

    request = PublishRequest(
        platform="x",
        draft=writer_output,
        visuals=visual_output,
        safety=safety_output,
        idempotency_key=idempotency_key,
        dry_run=dry_run,
    )
    payload = PublisherInput(request=request)

    pub_kwargs: dict[str, object] = {}
    if isinstance(x_pub_cls, type):
        pub_kwargs["token_store"] = token_store
        if http_client is not None:
            pub_kwargs["http_client"] = http_client
    publisher = x_pub_cls(**pub_kwargs)  # type: ignore[arg-type]

    try:
        with activity_scope(activity_cb, node="publisher"):
            envelope = await publisher(payload, idempotency_key=idempotency_key)
    except Exception as exc:
        if creds_err_cls is not None and isinstance(exc, creds_err_cls):
            msg = (
                "X API credentials are not configured. "
                "Connect your X account via OAuth 2.0, set OPENXAGENT_X_* keys, or use Dry-Run."
            )
            raise PublishExecutionError(msg, code="credentials_missing") from exc
        msg = f"X publish failed: {exc}"
        raise PublishExecutionError(msg) from exc

    if not envelope.ok or envelope.value is None:
        err_msg = envelope.error.message if envelope.error is not None else "X publish call failed"
        err_code = envelope.error.code if envelope.error is not None else "publish_failed"
        if "credential" in err_msg.lower() or "auth" in err_code.lower():
            raise PublishExecutionError(err_msg, code="credentials_missing")
        raise PublishExecutionError(err_msg, code=err_code)

    receipt_obj: PublishReceipt = envelope.value.receipt
    parsed = receipt_parser(receipt_obj, default_dry_run=dry_run)
    if parsed is None:
        msg = "XPublisher returned an invalid receipt"
        raise PublishExecutionError(msg)
    pub_tweet_urls = getattr(publisher, "last_tweet_urls", None)
    if not dry_run and isinstance(pub_tweet_urls, list) and pub_tweet_urls:
        parsed.tweet_urls = [str(u) for u in pub_tweet_urls if isinstance(u, str) and u.strip()]
    return parsed
