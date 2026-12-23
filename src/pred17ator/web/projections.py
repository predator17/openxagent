"""Pure state parsers, catalog coercions, and publish-payload builders for Studio."""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
import re
from typing import cast
from uuid import UUID, uuid4

import structlog

from pred17ator.models.base import TraceMetadata
from pred17ator.models.safety import SafetyFlag, SafetyOutput
from pred17ator.models.user import HumanCheckpointDecision, TopicSelectionDecision, UserFeedback
from pred17ator.models.visual import VisualAsset, VisualOutput
from pred17ator.models.writer import WriterOutput, XThreadAdaptation
from pred17ator.web.schemas import (
    DEFAULT_IMAGE_MODEL,
    DEFAULT_THINKING_LEVEL,
    DEFAULT_VIDEO_DURATION_S,
    DEFAULT_VIDEO_RESOLUTION,
    RESUMABLE_STATUSES,
    THINKING_LEVELS,
    X_POST_CHAR_LIMIT,
    CampaignDetail,
    CampaignSummary,
    CatalogDefaultsInfo,
    CatalogModelItem,
    CitationItem,
    CriticDetail,
    DraftHistoryItem,
    DraftSource,
    MediaAssetItem,
    PipelineEventItem,
    ProviderModelsResponse,
    ProviderName,
    PublishReceiptItem,
    RubricDimensionItem,
    SafetyDetail,
    SafetyFlagItem,
    ScoutSignalItem,
    SelectTopicRequest,
    ThinkingLevel,
    TopicAlternativeItem,
    XThreadDetail,
    default_models_for_provider,
    utc_now_iso,
)

logger = structlog.get_logger(__name__)

_DEFAULT_IMAGE_ESTIMATE_USD = 0.025
_IMAGE_RESOLUTION_ESTIMATE_USD: dict[str, float] = {
    "512": 0.015,
    "0.5K": 0.015,
    "1K": 0.025,
    "2K": 0.050,
    "4K": 0.080,
    "8K": 0.160,
}
_DEFAULT_VIDEO_ESTIMATE_USD = 0.278
_DEFAULT_POLISH_ESTIMATE_USD = 0.005
_OMNI_PER_SECOND_USD: dict[str, float] = {
    "360p": 0.023172,
    "480p": 0.040000,
    "720p": 0.069504,
    "1080p": 0.104256,
    "4K": 0.208512,
}
_NB3_ASPECT_RATIOS: list[str] = [
    "16:9",
    "1:1",
    "9:16",
    "4:5",
    "3:4",
    "4:3",
    "3:2",
    "2:3",
    "21:9",
    "5:4",
    "1:4",
    "4:1",
    "1:8",
    "8:1",
]
_MIN_SAFETY_DESC_LEN = 5
_TITLE_PREVIEW_LEN = 72


def _to_plain_dict(obj: object) -> dict[str, object] | None:
    """Convert a Pydantic model or Mapping into a plain dict, or return None."""
    if isinstance(obj, Mapping):
        return {str(k): v for k, v in obj.items()}
    model_dump = getattr(obj, "model_dump", None)
    if callable(model_dump):
        dumped = model_dump(mode="json")
        if isinstance(dumped, dict):
            return cast("dict[str, object]", dumped)
    return None


def _as_float(val: object, default: float = 0.0) -> float:
    """Coerce numeric-like value to float safely."""
    if isinstance(val, int | float):
        return float(val)
    if isinstance(val, str):
        with suppress(ValueError):
            return float(val)
    return default


def _as_int(val: object, default: int = 0) -> int:
    """Coerce numeric-like value to int safely."""
    if isinstance(val, bool):
        return int(val)
    if isinstance(val, int):
        return val
    if isinstance(val, float):
        return int(val)
    if isinstance(val, str):
        with suppress(ValueError):
            return int(val)
    return default


def _as_str_list(val: object) -> list[str]:
    """Coerce an iterable of values to ``list[str]``."""
    if isinstance(val, list):
        return [str(item) for item in val]
    return []


def _estimate_video_usd(resolution: str | None, duration_s: int | None) -> float:
    """Estimate Google Omni 1.2 Flash clip cost from resolution and duration."""
    res = resolution or DEFAULT_VIDEO_RESOLUTION
    dur = duration_s if duration_s is not None else DEFAULT_VIDEO_DURATION_S
    rate = _OMNI_PER_SECOND_USD.get(res, _OMNI_PER_SECOND_USD[DEFAULT_VIDEO_RESOLUTION])
    return round(rate * max(3, min(30, dur)), 6)


def _curated_fallback_catalog(provider: ProviderName) -> ProviderModelsResponse:
    """Return curated offline model defaults when live provider metadata is unavailable."""
    def_reasoning, def_image, def_video = default_models_for_provider(provider)
    prefix = "" if provider == "gemini" else "google/"
    reasoning = [
        CatalogModelItem(
            id=f"{prefix}gemini-4-neon",
            name="Gemini 4 Neon",
            provider=provider,
            modality="reasoning",
            description="Google flagship reasoning model for X threads, critic, and safety.",
            context_length=1_048_576,
            max_output_tokens=65_536,
            input_cost_per_1m=3.0,
            output_cost_per_1m=15.0,
            pricing_summary="$3.00 / $15.00 per 1M",
            supports_reasoning=True,
            supported_efforts=["xhigh", "high", "medium", "low"],
            max_effort="xhigh",
            recommended=True,
        ),
        CatalogModelItem(
            id=f"{prefix}gemini-4-hydrogen",
            name="Gemini 4 Hydrogen",
            provider=provider,
            modality="reasoning",
            description="Fast high-efficiency Gemini 4 reasoning model.",
            context_length=1_048_576,
            max_output_tokens=65_536,
            input_cost_per_1m=1.5,
            output_cost_per_1m=7.5,
            pricing_summary="$1.50 / $7.50 per 1M",
            supports_reasoning=True,
            supported_efforts=["xhigh", "high", "medium", "low"],
            max_effort="xhigh",
            recommended=False,
        ),
        CatalogModelItem(
            id=f"{prefix}gemini-4-carbon",
            name="Gemini 4 Carbon",
            provider=provider,
            modality="reasoning",
            description="High-precision Gemini 4 reasoning model.",
            context_length=1_048_576,
            max_output_tokens=32_768,
            input_cost_per_1m=4.0,
            output_cost_per_1m=20.0,
            pricing_summary="$4.00 / $20.00 per 1M",
            supports_reasoning=True,
            supported_efforts=["high", "medium", "low"],
            max_effort="high",
            recommended=False,
        ),
    ]
    image = [
        CatalogModelItem(
            id=f"{prefix}gemini-nano-banana-3",
            name="Nano Banana 3",
            provider=provider,
            modality="image",
            description="Latest Google raster image generation model (1K-8K).",
            pricing_summary="~$0.025 / 1K image",
            supported_resolutions=["1K", "2K", "4K", "8K"],
            supported_aspect_ratios=list(_NB3_ASPECT_RATIOS),
            supported_backgrounds=["auto", "opaque", "transparent"],
            supported_output_formats=["png", "jpeg", "webp"],
            supports_seed=False,
            supports_negative_prompt=False,
            recommended=True,
        ),
    ]
    video = [
        CatalogModelItem(
            id=f"{prefix}gemini-omni-1.2-flash",
            name="Google Omni 1.2 Flash",
            provider=provider,
            modality="video",
            description="Latest Google Omni multimodal video model with native synchronized audio.",
            pricing_summary="$0.070/s @ 720p (~$0.28 / 4s)",
            supported_resolutions=["360p", "720p", "1080p", "4K"],
            supported_aspect_ratios=["16:9", "9:16"],
            supported_durations=list(range(3, 16)),
            supported_output_formats=["mp4"],
            supported_fps=[24],
            has_native_audio=True,
            supports_audio_toggle=False,
            supports_seed=(provider == "openrouter"),
            supports_negative_prompt=False,
            recommended=True,
        ),
    ]
    return ProviderModelsResponse(
        provider=provider,
        fetched_at=utc_now_iso(),
        from_cache=False,
        live=False,
        defaults=CatalogDefaultsInfo(
            reasoning=def_reasoning,
            image=def_image,
            video=def_video,
            thinking_level=DEFAULT_THINKING_LEVEL,
        ),
        thinking_levels=list(THINKING_LEVELS),
        reasoning=reasoning,
        image=image,
        video=video,
    )


def _coerce_catalog_item(
    raw: object,
    provider: ProviderName,
    modality: str,
) -> CatalogModelItem | None:
    """Convert an arbitrary catalog entry object/dict into ``CatalogModelItem``."""
    data = _to_plain_dict(raw)
    if data is None or not data.get("id"):
        return None
    norm_modality = (
        "image" if modality == "image" else ("video" if modality == "video" else "reasoning")
    )
    raw_durs = data.get("supported_durations")
    durations = (
        [int(d) for d in raw_durs if isinstance(d, int | float) and not isinstance(d, bool)]
        if isinstance(raw_durs, list)
        else []
    )
    created_raw = data.get("created")
    ctx_raw = data.get("context_length")
    out_raw = data.get("max_output_tokens")
    in_cost_raw = data.get("input_cost_per_1m")
    out_cost_raw = data.get("output_cost_per_1m")
    max_eff_raw = data.get("max_effort")
    raw_fps = data.get("supported_fps")
    supported_fps = (
        [
            int(f)
            for f in raw_fps
            if isinstance(f, int | float) and not isinstance(f, bool) and int(f) > 0
        ]
        if isinstance(raw_fps, list)
        else [24]
    )
    if not supported_fps:
        supported_fps = [24]
    raw_formats = _as_str_list(data.get("supported_output_formats"))
    if not raw_formats:
        raw_formats = ["mp4"] if norm_modality == "video" else ["png", "jpeg", "webp"]
    return CatalogModelItem(
        id=str(data["id"]),
        name=str(data.get("name") or data["id"]),
        provider=provider,
        modality=norm_modality,
        description=str(data.get("description") or ""),
        created=_as_int(created_raw) if created_raw is not None else None,
        context_length=_as_int(ctx_raw) if ctx_raw is not None else None,
        max_output_tokens=_as_int(out_raw) if out_raw is not None else None,
        input_cost_per_1m=_as_float(in_cost_raw) if in_cost_raw is not None else None,
        output_cost_per_1m=_as_float(out_cost_raw) if out_cost_raw is not None else None,
        pricing_summary=str(data.get("pricing_summary") or ""),
        supports_reasoning=bool(data.get("supports_reasoning", norm_modality == "reasoning")),
        supported_efforts=_as_str_list(data.get("supported_efforts")),
        max_effort=str(max_eff_raw) if max_eff_raw is not None else None,
        supported_resolutions=_as_str_list(data.get("supported_resolutions")),
        supported_aspect_ratios=_as_str_list(data.get("supported_aspect_ratios")),
        supported_durations=durations,
        supported_backgrounds=_as_str_list(data.get("supported_backgrounds")),
        supported_output_formats=raw_formats,
        supported_fps=supported_fps,
        has_native_audio=bool(data.get("has_native_audio", False)),
        supports_audio_toggle=bool(data.get("supports_audio_toggle", False)),
        supports_seed=bool(data.get("supports_seed", False)),
        supports_negative_prompt=bool(data.get("supports_negative_prompt", False)),
        recommended=bool(data.get("recommended", False)),
    )


def _coerce_catalog_response(
    raw: object,
    provider: ProviderName,
) -> ProviderModelsResponse:
    """Convert ``ProviderModelCatalog`` or plain mapping into ``ProviderModelsResponse``."""
    if isinstance(raw, ProviderModelsResponse):
        return raw
    data = _to_plain_dict(raw)
    if data is None:
        return _curated_fallback_catalog(provider)
    def_reasoning, def_image, def_video = default_models_for_provider(provider)
    raw_defaults = _to_plain_dict(data.get("defaults")) or {}
    raw_tl = str(raw_defaults.get("thinking_level") or DEFAULT_THINKING_LEVEL)
    norm_tl: ThinkingLevel = raw_tl if raw_tl in THINKING_LEVELS else DEFAULT_THINKING_LEVEL
    defaults = CatalogDefaultsInfo(
        reasoning=str(raw_defaults.get("reasoning") or def_reasoning),
        image=str(raw_defaults.get("image") or def_image),
        video=str(raw_defaults.get("video") or def_video),
        thinking_level=norm_tl,
    )
    raw_levels = data.get("thinking_levels")
    parsed_levels: list[ThinkingLevel] = []
    if isinstance(raw_levels, list):
        for lvl in raw_levels:
            s_lvl = str(lvl)
            if s_lvl in THINKING_LEVELS:
                parsed_levels.append(s_lvl)
    if not parsed_levels:
        parsed_levels = list(THINKING_LEVELS)

    def _convert_list(key: str) -> list[CatalogModelItem]:
        entries = data.get(key)
        if not isinstance(entries, list):
            return []
        return [
            item
            for entry in entries
            if (item := _coerce_catalog_item(entry, provider, key)) is not None
        ]

    return ProviderModelsResponse(
        provider=provider,
        fetched_at=str(data.get("fetched_at") or utc_now_iso()),
        from_cache=bool(data.get("from_cache", False)),
        live=bool(data.get("live", False)),
        defaults=defaults,
        thinking_levels=parsed_levels,
        reasoning=_convert_list("reasoning"),
        image=_convert_list("image"),
        video=_convert_list("video"),
    )


def _render_thread_markdown(posts: list[str]) -> str:
    """Format X thread posts into clean readable Markdown."""
    if not posts:
        return ""
    if len(posts) == 1:
        return posts[0]
    sections = [f"### Post {idx + 1}/{len(posts)}\n\n{body}" for idx, body in enumerate(posts)]
    return "\n\n---\n\n".join(sections)


def _media_url_from_uri(uri: str, kind: str) -> tuple[str, str]:
    """Derive ``(/api/media/{subdir}/{filename}, filename)`` from a local asset URI."""
    raw = uri.removeprefix("file://")
    filename = Path(raw).name or f"{uuid4().hex}.{'mp4' if kind == 'video' else 'png'}"
    subdir = "videos" if kind == "video" else "images"
    return f"/api/media/{subdir}/{filename}", filename


def _extract_hashtags(posts: list[str]) -> list[str]:
    """Extract unique hashtags in order of appearance across X posts."""
    seen: set[str] = set()
    tags: list[str] = []
    for post in posts:
        for match in re.findall(r"#([A-Za-z0-9_]+)", post):
            tag = f"#{match}"
            if tag.lower() not in seen:
                seen.add(tag.lower())
                tags.append(tag)
    return tags


def _infer_last_completed_node(events: list[PipelineEventItem]) -> str | None:
    """Return the most recent non-supervisor ``node_end`` node from ``events``."""
    for event in reversed(events):
        if event.type == "node_end" and event.node and event.node != "supervisor":
            return event.node
    return None


def _parse_topic_item(raw: object, index: int) -> TopicAlternativeItem | None:
    """Parse a TopicProposal model or dict into ``TopicAlternativeItem``."""
    data = _to_plain_dict(raw)
    if data is None or not data.get("title"):
        return None
    raw_cites = data.get("citations")
    citations: list[CitationItem] = []
    if isinstance(raw_cites, list):
        for entry in raw_cites:
            cite_dict = _to_plain_dict(entry)
            if cite_dict is not None:
                citations.append(
                    CitationItem(
                        url=str(cite_dict.get("url", "")),
                        title=str(cite_dict.get("title", "")),
                        snippet=str(cite_dict.get("snippet", "")),
                        source_type=str(cite_dict.get("source_type", "web")),
                    )
                )
    return TopicAlternativeItem(
        index=index,
        title=str(data.get("title", "")),
        angle=str(data.get("angle", "")),
        rationale=str(data.get("rationale", "")),
        virality_score=max(0.0, min(1.0, _as_float(data.get("virality_score")))),
        mood_alignment=max(-1.0, min(1.0, _as_float(data.get("mood_alignment")))),
        projected_engagement=max(0.0, _as_float(data.get("projected_engagement"))),
        citations=citations,
    )


def _parse_scout_signals(raw_signals: object) -> list[ScoutSignalItem]:
    """Parse Scout signal dicts/models into ``list[ScoutSignalItem]``."""
    if not isinstance(raw_signals, list):
        return []
    parsed: list[ScoutSignalItem] = []
    for entry in raw_signals:
        data = _to_plain_dict(entry)
        if data is None or not data.get("keyword"):
            continue
        captured = data.get("captured_at")
        parsed.append(
            ScoutSignalItem(
                keyword=str(data["keyword"]),
                platform=str(data.get("platform", "x")),
                virality_score=max(0.0, min(1.0, _as_float(data.get("virality_score")))),
                sentiment_score=max(-1.0, min(1.0, _as_float(data.get("sentiment_score")))),
                sample_posts=_as_str_list(data.get("sample_posts")),
                captured_at=str(captured) if captured is not None else None,
            )
        )
    return parsed


def _parse_critic(raw: object) -> CriticDetail | None:
    """Parse a CriticOutput model or dict into ``CriticDetail``."""
    data = _to_plain_dict(raw)
    if data is None or "overall_score" not in data:
        return None
    rubric_items: list[RubricDimensionItem] = []
    raw_rubric = data.get("rubric")
    if isinstance(raw_rubric, list):
        for entry in raw_rubric:
            rdict = _to_plain_dict(entry)
            if rdict is None:
                continue
            rubric_items.append(
                RubricDimensionItem(
                    dimension=str(rdict.get("dimension", "")),
                    weight=max(0.0, min(1.0, _as_float(rdict.get("weight")))),
                    score=max(0.0, min(100.0, _as_float(rdict.get("score")))),
                    rationale=str(rdict.get("rationale", "")),
                )
            )
    delta_raw = data.get("delta_vs_previous")
    return CriticDetail(
        iteration=max(0, _as_int(data.get("iteration"))),
        overall_score=max(0.0, min(100.0, _as_float(data.get("overall_score")))),
        weighted_average=max(
            0.0,
            min(100.0, _as_float(data.get("weighted_average", data.get("overall_score")))),
        ),
        quality_band=str(data.get("quality_band", "amber")),
        delta_vs_previous=_as_float(delta_raw) if delta_raw is not None else None,
        rubric=rubric_items,
        rubric_failures=_as_str_list(data.get("rubric_failures")),
        revise_suggestions=_as_str_list(data.get("revise_suggestions")),
        factual_accuracy_pct=max(0.0, min(100.0, _as_float(data.get("factual_accuracy_pct")))),
    )


def _parse_safety(raw: object) -> SafetyDetail | None:
    """Parse a SafetyOutput model or dict into ``SafetyDetail``."""
    data = _to_plain_dict(raw)
    if data is None or "passed" not in data:
        return None
    flags: list[SafetyFlagItem] = []
    raw_flags = data.get("flags")
    if isinstance(raw_flags, list):
        for entry in raw_flags:
            fdict = _to_plain_dict(entry)
            if fdict is None:
                continue
            rule_raw = fdict.get("rule_id")
            flags.append(
                SafetyFlagItem(
                    category=str(fdict.get("category", "policy_risk")),
                    severity=str(fdict.get("severity", "medium")),
                    description=str(fdict.get("description", "")),
                    source_text_snippet=str(fdict.get("source_text_snippet", "")),
                    rule_id=str(rule_raw) if rule_raw is not None else None,
                    confidence=max(0.0, min(1.0, _as_float(fdict.get("confidence"), 1.0))),
                )
            )
    return SafetyDetail(
        passed=bool(data.get("passed", False)),
        risk_score=max(0.0, min(1.0, _as_float(data.get("risk_score")))),
        recommended_action=str(data.get("recommended_action", "approve")),
        flags=flags,
    )


def _parse_media_assets(raw_visual: object) -> list[MediaAssetItem]:
    """Parse a VisualOutput model/dict or list of VisualAssets into ``list[MediaAssetItem]``."""
    raw_list: list[object] = []
    if isinstance(raw_visual, list):
        raw_list = raw_visual
    else:
        vdict = _to_plain_dict(raw_visual)
        if vdict is not None and isinstance(vdict.get("assets"), list):
            raw_list = cast("list[object]", vdict["assets"])
    items: list[MediaAssetItem] = []
    for entry in raw_list:
        adict = _to_plain_dict(entry)
        if adict is None:
            continue
        kind_str = str(adict.get("kind", "image"))
        kind = "video" if kind_str == "video" else "image"
        uri = str(adict.get("uri", adict.get("url", "")))
        url, filename = _media_url_from_uri(uri, kind)
        width_raw = adict.get("width_px")
        height_raw = adict.get("height_px")
        dur_raw = adict.get("duration_s")
        att_raw = adict.get("attached_tweet_index")
        fps_raw = adict.get("fps")
        has_audio_raw = adict.get("has_audio")
        seed_raw = adict.get("seed")
        items.append(
            MediaAssetItem(
                asset_id=str(adict.get("asset_id") or uuid4()),
                kind=kind,
                url=url,
                filename=filename,
                mime_type=str(
                    adict.get("mime_type", "video/mp4" if kind == "video" else "image/png")
                ),
                width_px=_as_int(width_raw) if width_raw is not None else None,
                height_px=_as_int(height_raw) if height_raw is not None else None,
                duration_s=_as_float(dur_raw) if dur_raw is not None else None,
                prompt=str(adict.get("prompt", "")),
                style=str(adict["style"]) if adict.get("style") is not None else None,
                resolution=(
                    str(adict["resolution"]) if adict.get("resolution") is not None else None
                ),
                aspect_ratio=(
                    str(adict["aspect_ratio"]) if adict.get("aspect_ratio") is not None else None
                ),
                fps=_as_int(fps_raw) if fps_raw is not None else None,
                has_audio=bool(has_audio_raw) if has_audio_raw is not None else None,
                output_format=(
                    str(adict["output_format"]) if adict.get("output_format") is not None else None
                ),
                seed=_as_int(seed_raw) if seed_raw is not None else None,
                provider=str(adict.get("provider", DEFAULT_IMAGE_MODEL)),
                cost_usd=max(0.0, _as_float(adict.get("cost_usd"))),
                attached_tweet_index=_as_int(att_raw) if att_raw is not None else None,
            )
        )
    return items


def _parse_publish_receipt(
    raw: object,
    *,
    default_dry_run: bool = True,
) -> PublishReceiptItem | None:
    """Parse a PublishReceipt or PublisherOutput dict/model into ``PublishReceiptItem``."""
    data = _to_plain_dict(raw)
    if data is None:
        return None
    if "receipts" in data and isinstance(data["receipts"], list) and data["receipts"]:
        nested = _to_plain_dict(data["receipts"][0])
        if nested is None:
            return None
        data = nested
    if "external_id" not in data and "status" not in data:
        return None
    err_raw = data.get("error")
    err_msg: str | None = None
    if isinstance(err_raw, Mapping):
        err_msg = str(err_raw.get("message", ""))
    elif err_raw is not None:
        err_msg = str(err_raw)
    status = str(data.get("status", "dry_run_ok"))
    url_raw = data.get("url")
    url_str = str(url_raw) if url_raw is not None else None
    tweet_urls = _as_str_list(data.get("tweet_urls"))
    if not tweet_urls and url_str:
        tweet_urls = [url_str]
    return PublishReceiptItem(
        platform="x",
        external_id=str(data.get("external_id", "")),
        url=url_str,
        status=status,
        dry_run=bool(data.get("dry_run", status == "dry_run_ok" or default_dry_run)),
        idempotency_key=str(data.get("idempotency_key", "")),
        published_at=str(data.get("published_at") or utc_now_iso()),
        tweet_urls=tweet_urls,
        error=err_msg,
    )


def _build_topic_decision_payload(req: SelectTopicRequest) -> TopicSelectionDecision:
    """Construct ``TopicSelectionDecision`` from a topic-selection API request."""
    return TopicSelectionDecision(
        selected_index=req.index,
        custom_title=req.custom_title,
        custom_angle=req.custom_angle,
    )


def _build_human_decision(
    *,
    approved: bool,
    hmac_token: str,
    feedback_text: str | None = None,
    sentiment: str = "approve",
    edited_posts: list[str] | None = None,
) -> HumanCheckpointDecision:
    """Construct ``HumanCheckpointDecision`` for resuming ``human_checkpoint``."""
    now = datetime.now(UTC)
    feedback: UserFeedback | None = None
    if not approved or feedback_text:
        if sentiment == "revise":
            sent_literal = "revise"
        elif sentiment == "reject":
            sent_literal = "reject"
        else:
            sent_literal = "approve"
        feedback = UserFeedback(
            free_text=feedback_text or ("Rejected by reviewer" if not approved else "Approved"),
            sentiment=sent_literal,
            received_at=now,
        )
    return HumanCheckpointDecision.model_validate(
        {
            "approved": approved,
            "feedback": feedback,
            "channel": "ui",
            "hmac_token": hmac_token,
            "edited_posts": edited_posts,
        }
    )


def _build_writer_output_for_publish(campaign: CampaignDetail) -> WriterOutput:
    """Construct a valid ``WriterOutput`` from the campaign's current X thread."""
    posts = campaign.x_thread.posts if campaign.x_thread is not None else []
    media_uris = [m.url for m in campaign.media]
    x_thread = XThreadAdaptation.model_validate(
        {
            "thread_posts": posts,
            "media_attachments": media_uris,
            "hashtags": list(campaign.x_thread.hashtags) if campaign.x_thread is not None else [],
            "mode": campaign.mode,
        }
    )
    return WriterOutput.model_validate(
        {
            "draft_markdown": campaign.draft_markdown or _render_thread_markdown(posts),
            "x_thread": x_thread,
            "confidence_score": 0.9,
            "sources": [
                c.url
                for c in (campaign.selected_topic.citations if campaign.selected_topic else [])
                if c.url
            ],
        }
    )


def _build_safety_output_for_publish(safety: SafetyDetail) -> SafetyOutput:
    """Construct a valid ``SafetyOutput`` from ``SafetyDetail``."""
    flags = [
        SafetyFlag.model_validate(
            {
                "category": item.category,
                "severity": item.severity,
                "description": (
                    item.description
                    if len(item.description) >= _MIN_SAFETY_DESC_LEN
                    else f"{item.description} flag"
                ),
                "source_text_snippet": item.source_text_snippet[:400],
                "rule_id": item.rule_id,
                "confidence": item.confidence,
            }
        )
        for item in safety.flags
    ]
    return SafetyOutput.model_validate(
        {
            "passed": safety.passed,
            "risk_score": safety.risk_score,
            "flags": flags,
            "recommended_action": safety.recommended_action,
        }
    )


def _safety_allows_publish(safety: SafetyDetail | None) -> bool:
    """Return True only when safety passed and did not recommend blocking."""
    return safety is not None and safety.passed and safety.recommended_action != "block"


def _safety_explicitly_failed(safety: SafetyDetail | None) -> bool:
    """Return True when a safety verdict exists and failed or recommended blocking."""
    return safety is not None and (not safety.passed or safety.recommended_action == "block")


def _fail_closed_safety_detail(description: str) -> SafetyDetail:
    """Build a fail-closed blocked ``SafetyDetail`` for unparseable safety payloads."""
    return SafetyDetail(
        passed=False,
        risk_score=1.0,
        recommended_action="block",
        flags=[
            SafetyFlagItem(
                category="policy_risk",
                severity="high",
                description=description,
                source_text_snippet="",
                rule_id="safety_fail_closed",
                confidence=1.0,
            )
        ],
    )


def _build_visual_output_for_publish(
    media: list[MediaAssetItem],
    drafts_dir: Path,
) -> VisualOutput | None:
    """Construct a valid ``VisualOutput`` referencing local media paths if present."""
    if not media:
        return None
    assets: list[VisualAsset] = []
    for item in media:
        subdir = "videos" if item.kind == "video" else "images"
        local_path = drafts_dir / subdir / item.filename
        try:
            asset_uuid = UUID(item.asset_id)
        except ValueError:
            asset_uuid = uuid4()
        try:
            assets.append(
                VisualAsset.model_validate(
                    {
                        "asset_id": asset_uuid,
                        "kind": item.kind,
                        "uri": str(local_path),
                        "mime_type": item.mime_type,
                        "width_px": item.width_px or (1280 if item.kind == "image" else None),
                        "height_px": item.height_px or (720 if item.kind == "image" else None),
                        "duration_s": item.duration_s if item.kind == "video" else None,
                        "prompt": item.prompt,
                        "clip_similarity": 1.0,
                        "provider": item.provider,
                        "cost_usd": item.cost_usd,
                        "attached_tweet_index": item.attached_tweet_index,
                    }
                )
            )
        except Exception:
            logger.debug("skip_incompatible_visual_asset_for_publish", asset_id=item.asset_id)
    if not assets:
        return None
    return VisualOutput(
        assets=assets,
        avg_clip_similarity=1.0,
        style_consistency_passed=True,
        trace=TraceMetadata.unset(),
    )


def summarize_campaign(campaign: CampaignDetail) -> CampaignSummary:
    """Build a compact ``CampaignSummary`` for the sidebar list."""
    title = (
        campaign.selected_topic.title
        if campaign.selected_topic is not None and campaign.selected_topic.title
        else campaign.demand[:_TITLE_PREVIEW_LEN]
    )
    tweet_count = len(campaign.x_thread.posts) if campaign.x_thread is not None else 0
    return CampaignSummary(
        thread_id=campaign.thread_id,
        demand=campaign.demand,
        title=title,
        mode=campaign.mode,
        status=campaign.status,
        active_node=campaign.active_node,
        last_completed_node=campaign.last_completed_node,
        resumable=campaign.status in RESUMABLE_STATUSES,
        x_search_degraded=campaign.x_search_degraded,
        provider=campaign.provider,
        thinking_level=campaign.thinking_level,
        tweet_count=tweet_count,
        media_count=len(campaign.media),
        critic_score=campaign.critic.overall_score if campaign.critic is not None else None,
        cost_usd=campaign.cost.total_usd,
        created_at=campaign.created_at,
        updated_at=campaign.updated_at,
    )


def build_initial_graph_state(campaign: CampaignDetail) -> dict[str, object]:
    """Build the initial ``GraphState`` dictionary from a campaign's brief & config."""
    config = campaign.config
    return {
        "thread_id": campaign.thread_id,
        "user_demand": campaign.demand,
        "post_mode": config.mode,
        "llm_provider": config.provider,
        "reasoning_model": config.reasoning_model,
        "image_model": config.image_model,
        "video_model": config.video_model,
        "thinking_level": config.thinking_level,
        "messages": [],
        "iteration_count": {
            "editor_critic": 0,
            "researcher": 0,
            "human_editor": 0,
            "safety": 0,
        },
        "pause_for_topic_selection": config.pause_for_topic,
        "generate_images": config.generate_images,
        "generate_video": config.generate_video,
        "image_count": config.image_count,
        "safety_agent_enabled": True,
        "dry_run": True,
    }


def media_config_from_campaign(campaign: CampaignDetail) -> dict[str, object]:
    """Extract all image and video generation parameters from ``campaign.config``."""
    cfg = campaign.config
    return {
        "image_resolution": cfg.image_resolution,
        "image_aspect_ratio": cfg.image_aspect_ratio,
        "image_background": cfg.image_background,
        "image_output_format": cfg.image_output_format,
        "image_output_quality": cfg.image_output_quality,
        "image_style_preset": cfg.image_style_preset,
        "image_negative_prompt": cfg.image_negative_prompt,
        "image_seed": cfg.image_seed,
        "video_resolution": cfg.video_resolution,
        "video_aspect_ratio": cfg.video_aspect_ratio,
        "video_duration_s": cfg.video_duration_s,
        "video_generate_audio": cfg.video_generate_audio,
        "video_audio_prompt": cfg.video_audio_prompt,
        "video_fps": cfg.video_fps,
        "video_camera_motion": cfg.video_camera_motion,
        "video_negative_prompt": cfg.video_negative_prompt,
        "video_seed": cfg.video_seed,
    }


def extract_snapshot_interrupts(snapshot: object) -> list[object]:
    """Extract any pending LangGraph interrupt items from a ``StateSnapshot``."""
    if snapshot is None:
        return []
    tasks = getattr(snapshot, "tasks", None)
    if not isinstance(tasks, tuple | list):
        return []
    found: list[object] = []
    for task_item in tasks:
        intr = getattr(task_item, "interrupts", None)
        if not intr:
            continue
        if isinstance(intr, tuple | list):
            found.extend(intr)
        else:
            found.append(intr)
    return found


def extract_snapshot_next_nodes(snapshot: object) -> list[str]:
    """Extract pending ``next`` node names from a LangGraph ``StateSnapshot``."""
    if snapshot is None:
        return []
    raw_next = getattr(snapshot, "next", None)
    if isinstance(raw_next, tuple | list):
        return [str(node) for node in raw_next if node]
    return []


def append_draft_history(
    campaign: CampaignDetail,
    posts: list[str],
    draft_markdown: str,
    *,
    source: DraftSource,
    note: str | None = None,
) -> None:
    """Append a version snapshot to ``campaign.draft_history`` if content changed."""
    if campaign.draft_history and campaign.draft_history[-1].posts == posts:
        return
    campaign.draft_history.append(
        DraftHistoryItem(
            version=len(campaign.draft_history) + 1,
            posts=list(posts),
            draft_markdown=draft_markdown,
            source=source,
            note=note,
            created_at=utc_now_iso(),
        )
    )


def sync_media_attachments_to_thread(campaign: CampaignDetail) -> None:
    """Sync ``MediaAssetItem.attached_tweet_index`` onto ``campaign.x_thread.attachments``."""
    if campaign.x_thread is None:
        return
    attachments: dict[int, list[str]] = {}
    for asset in campaign.media:
        if asset.attached_tweet_index is not None:
            attachments.setdefault(asset.attached_tweet_index, []).append(asset.asset_id)
    campaign.x_thread = campaign.x_thread.model_copy(update={"attachments": attachments})


def project_draft(campaign: CampaignDetail, raw_draft: object, node_name: str) -> None:
    """Project ``WriterOutput`` into ``campaign.x_thread`` and ``draft_history``."""
    ddict = _to_plain_dict(raw_draft)
    if ddict is None:
        return
    x_dict = _to_plain_dict(ddict.get("x_thread")) or {}
    posts = _as_str_list(x_dict.get("thread_posts") or x_dict.get("posts"))
    draft_md = str(ddict.get("draft_markdown") or _render_thread_markdown(posts))
    if not posts and draft_md:
        posts = [draft_md[:X_POST_CHAR_LIMIT]]
    hashtags = _as_str_list(x_dict.get("hashtags")) or _extract_hashtags(posts)
    est_raw = x_dict.get("estimated_impressions")
    prev_attachments = campaign.x_thread.attachments if campaign.x_thread is not None else {}
    campaign.x_thread = XThreadDetail(
        posts=posts,
        hashtags=hashtags,
        estimated_impressions=_as_int(est_raw) if est_raw is not None else None,
        attachments=dict(prev_attachments),
    )
    campaign.draft_markdown = draft_md
    source: DraftSource = "revise" if node_name == "editor" else "pipeline"
    append_draft_history(campaign, posts, draft_md, source=source)


def project_messages(
    campaign: CampaignDetail,
    node_name: str,
    messages: list[object],
) -> None:
    """Extract Scout signals, Topic alternatives, or Publisher receipts from AIMessages."""
    import json  # noqa: PLC0415

    for msg in messages:
        additional = getattr(msg, "additional_kwargs", None)
        if isinstance(additional, Mapping) and isinstance(additional.get("alternatives"), list):
            alts = [
                item
                for idx, alt in enumerate(cast("list[object]", additional["alternatives"]))
                if (item := _parse_topic_item(alt, idx)) is not None
            ]
            if alts:
                campaign.topic_alternatives = alts

        content = getattr(msg, "content", None)
        if not isinstance(content, str) or not content.strip().startswith("{"):
            continue
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError:
            continue
        if not isinstance(parsed, dict):
            continue
        if node_name == "scout" or "signals" in parsed:
            signals = _parse_scout_signals(parsed.get("signals"))
            if signals:
                campaign.scout_signals = signals
        if node_name == "publisher" or "receipts" in parsed:
            receipt = _parse_publish_receipt(parsed)
            if receipt is not None:
                campaign.publish_receipt = receipt


def project_discovery_delta(
    campaign: CampaignDetail,
    delta: Mapping[str, object],
) -> None:
    """Project Scout and TopicSelector state keys onto ``campaign``."""
    if "scout_signals" in delta:
        signals = _parse_scout_signals(delta["scout_signals"])
        if signals:
            campaign.scout_signals = signals

    raw_alts = delta.get("topic_alternatives")
    if isinstance(raw_alts, list):
        alts = [
            item
            for idx, entry in enumerate(raw_alts)
            if (item := _parse_topic_item(entry, idx)) is not None
        ]
        if alts:
            campaign.topic_alternatives = alts

    if delta.get("topic_proposal") is not None:
        parsed_topic = _parse_topic_item(delta["topic_proposal"], 0)
        if parsed_topic is not None:
            campaign.selected_topic = parsed_topic
            if not campaign.topic_alternatives:
                campaign.topic_alternatives = [parsed_topic]


def project_content_delta(
    campaign: CampaignDetail,
    node_name: str,
    delta: Mapping[str, object],
) -> None:
    """Project Writer, Editor, and VisualArtist outputs onto ``campaign``."""
    if delta.get("current_draft") is not None:
        project_draft(campaign, delta["current_draft"], node_name)

    if delta.get("visual_assets") is not None:
        assets = _parse_media_assets(delta["visual_assets"])
        if assets:
            campaign.media = assets
            sync_media_attachments_to_thread(campaign)


def project_review_delta(
    campaign: CampaignDetail,
    delta: Mapping[str, object],
) -> str | None:
    """Project Critic, Safety, Human, Publisher, and Supervisor outputs onto ``campaign``."""
    raw_critics = delta.get("critic_history")
    if isinstance(raw_critics, list) and raw_critics:
        parsed_critic = _parse_critic(raw_critics[-1])
        if parsed_critic is not None:
            campaign.critic = parsed_critic

    if delta.get("safety_report") is not None:
        parsed_safety = _parse_safety(delta["safety_report"])
        if parsed_safety is not None:
            campaign.safety = parsed_safety

    if delta.get("human_approved") is not None:
        campaign.human_approved = bool(delta["human_approved"])

    if delta.get("publish_receipt") is not None:
        parsed_receipt = _parse_publish_receipt(delta["publish_receipt"])
        if parsed_receipt is not None:
            campaign.publish_receipt = parsed_receipt

    if delta.get("published") is True and campaign.publish_receipt is None:
        campaign.status = "published"

    routing = _to_plain_dict(delta.get("routing_decision"))
    if routing is not None and routing.get("next_node"):
        next_node = str(routing["next_node"])
        if next_node != "end":
            return next_node
    return None


def apply_graph_delta(
    campaign: CampaignDetail,
    node_name: str,
    delta: Mapping[str, object],
) -> str | None:
    """Project a LangGraph node's state delta onto ``CampaignDetail``."""
    raw_messages = delta.get("messages")
    if isinstance(raw_messages, list):
        project_messages(campaign, node_name, raw_messages)

    project_discovery_delta(campaign, delta)
    project_content_delta(campaign, node_name, delta)
    return project_review_delta(campaign, delta)
