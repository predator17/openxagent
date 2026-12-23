"""Human-mimicking Playwright GUI end-to-end test suite for the Hybrid X Studio SPA.

Exercises EVERY user flow in the real compiled React 19 + Tailwind CSS v4 SPA
served by the real Uvicorn + FastAPI application against temp SQLite databases,
real Pillow PNGs, and valid ISO BMFF MP4 bytes ($0.00 OpenRouter / Gemini spend).

All interactions go through genuine browser actions via :class:`HumanActor`:
    - Real mouse hover + click (zero ``force=True``).
    - Real keyboard input (``press_sequentially``, ``ControlOrMeta+a``,
      ``Backspace``, ``ControlOrMeta+Enter``, ``Escape``, ``Tab``).
    - Real ``page.reload()`` persistence verification.
    - Strict zero-tolerance browser guard asserting zero uncaught ``pageerror``,
      zero ``console.error`` messages, and zero HTTP ``>= 500`` responses.
"""

from __future__ import annotations

import asyncio
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
import socket
import struct
import threading
import time
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, quote, urlparse
from uuid import uuid4

import httpx
from PIL import Image
import pytest
import uvicorn

from openxagent.models.activity import emit_activity
from openxagent.models.errors import BudgetExceededError, ErrorEnvelope
from openxagent.tools.publishing.x_oauth import XOAuth2TokenRecord, XTokenStore
from openxagent.web.app import create_app
from openxagent.web.manager import CampaignManager
from openxagent.web.schemas import (
    CampaignConfig,
    CampaignCostDetail,
    CampaignDetail,
    CatalogDefaultsInfo,
    CatalogModelItem,
    CriticDetail,
    MediaAssetItem,
    ProviderModelsResponse,
    PublishReceiptItem,
    RegenerateMediaRequest,
    SafetyDetail,
    TopicAlternativeItem,
    XThreadDetail,
    utc_now_iso,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Iterator

REPO_ROOT = Path(__file__).resolve().parents[2]
STATIC_DIR = REPO_ROOT / "src" / "openxagent" / "web" / "static"


# ---------------------------------------------------------------------------
# Deterministic real media byte builders (valid PNG + valid MP4 container)
# ---------------------------------------------------------------------------


def _make_png_bytes(color: tuple[int, int, int] = (29, 155, 240)) -> bytes:
    """Create a real 640x360 PNG image in memory via Pillow."""
    img = Image.new("RGB", (640, 360), color=color)
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _mp4_box(box_type: bytes, payload: bytes) -> bytes:
    """Pack an ISO BMFF box header + payload."""
    return struct.pack(">I4s", 8 + len(payload), box_type) + payload


def _make_valid_mp4_bytes() -> bytes:
    """Build a minimal structurally valid MP4 file (ftyp + moov + mdat) for Range & video tests."""
    ftyp = _mp4_box(b"ftyp", b"isom" + struct.pack(">I", 0x200) + b"isomiso2mp41")
    mvhd_body = struct.pack(">BBH", 0, 0, 0) + struct.pack(">IIII", 0, 0, 1000, 4000)
    mvhd_body += struct.pack(">IH", 0x00010000, 0x0100) + b"\x00" * 10
    mvhd_body += struct.pack(">9I", 0x00010000, 0, 0, 0, 0x00010000, 0, 0, 0, 0x40000000)
    mvhd_body += b"\x00" * 24 + struct.pack(">I", 2)
    moov = _mp4_box(b"moov", _mp4_box(b"mvhd", mvhd_body))
    mdat = _mp4_box(b"mdat", b"\x00" * 512)
    return ftyp + moov + mdat


# ---------------------------------------------------------------------------
# Offline controllable catalog, graph, and Studio manager
# ---------------------------------------------------------------------------


class _FakeModelCatalogService:
    """Deterministic ModelCatalogService for OpenRouter and Direct Gemini API."""

    def __init__(self) -> None:
        self.refresh_calls: list[str] = []

    async def get_catalog(
        self,
        provider: str = "openrouter",
        *,
        refresh: bool = False,
    ) -> ProviderModelsResponse:
        prov = "gemini" if provider == "gemini" else "openrouter"
        if refresh:
            self.refresh_calls.append(prov)

        if prov == "gemini":
            return ProviderModelsResponse(
                provider="gemini",
                fetched_at=utc_now_iso(),
                from_cache=not refresh,
                live=True,
                defaults=CatalogDefaultsInfo(
                    reasoning="gemini-4-neon",
                    image="gemini-nano-banana-3",
                    video="gemini-omni-1.2-flash",
                    thinking_level="max",
                ),
                thinking_levels=["minimal", "low", "medium", "high", "xhigh", "max"],
                reasoning=[
                    CatalogModelItem(
                        id="gemini-4-neon",
                        name="Gemini 4 Neon",
                        provider="gemini",
                        modality="reasoning",
                        description="Flagship direct Gemini reasoning model.",
                        pricing_summary="$3.00 / $15.00 per 1M",
                        supports_reasoning=True,
                        supported_efforts=["minimal", "low", "medium", "high", "max"],
                        max_effort="max",
                        recommended=True,
                    ),
                    CatalogModelItem(
                        id="gemini-4-carbon",
                        name="Gemini 4 Carbon",
                        provider="gemini",
                        modality="reasoning",
                        description="Precision direct Gemini reasoning model.",
                        pricing_summary="$4.00 / $20.00 per 1M",
                        supports_reasoning=True,
                        supported_efforts=["low", "medium", "high", "max"],
                        max_effort="max",
                        recommended=False,
                    ),
                ],
                image=[
                    CatalogModelItem(
                        id="gemini-nano-banana-3",
                        name="Nano Banana 3",
                        provider="gemini",
                        modality="image",
                        pricing_summary="~$0.025 / 1K image",
                        supported_resolutions=["1K", "2K", "4K", "8K"],
                        supported_aspect_ratios=[
                            "16:9",
                            "1:1",
                            "9:16",
                            "4:5",
                            "3:4",
                            "4:3",
                            "21:9",
                        ],
                        supported_backgrounds=["auto", "opaque", "transparent"],
                        supported_output_formats=["png", "jpeg", "webp"],
                        supports_seed=True,
                        supports_negative_prompt=True,
                        recommended=True,
                    )
                ],
                video=[
                    CatalogModelItem(
                        id="gemini-omni-1.2-flash",
                        name="Google Omni 1.2 Flash",
                        provider="gemini",
                        modality="video",
                        pricing_summary="$0.070/s @ 720p (~$0.28 / 4s)",
                        supported_resolutions=["360p", "720p", "1080p", "4K"],
                        supported_aspect_ratios=["16:9", "9:16"],
                        supported_durations=[3, 4, 6, 8, 10, 15],
                        supported_fps=[24, 30, 60],
                        has_native_audio=True,
                        supports_audio_toggle=False,
                        supports_seed=True,
                        supports_negative_prompt=True,
                        recommended=True,
                    )
                ],
            )

        return ProviderModelsResponse(
            provider="openrouter",
            fetched_at=utc_now_iso(),
            from_cache=not refresh,
            live=True,
            defaults=CatalogDefaultsInfo(
                reasoning="google/gemini-4-neon",
                image="google/gemini-nano-banana-3",
                video="google/gemini-omni-1.2-flash",
                thinking_level="max",
            ),
            thinking_levels=["minimal", "low", "medium", "high", "xhigh", "max"],
            reasoning=[
                CatalogModelItem(
                    id="google/gemini-4-neon",
                    name="Gemini 4 Neon",
                    provider="openrouter",
                    modality="reasoning",
                    description="Flagship Google reasoning model on OpenRouter.",
                    pricing_summary="$3.00 / $15.00 per 1M",
                    supports_reasoning=True,
                    supported_efforts=["minimal", "low", "medium", "high", "xhigh"],
                    max_effort="xhigh",
                    recommended=True,
                ),
                CatalogModelItem(
                    id="google/gemini-4-hydrogen",
                    name="Gemini 4 Hydrogen",
                    provider="openrouter",
                    modality="reasoning",
                    description="Fast high-efficiency Gemini 4 model.",
                    pricing_summary="$1.50 / $7.50 per 1M",
                    supports_reasoning=True,
                    supported_efforts=["low", "medium", "high", "xhigh"],
                    max_effort="xhigh",
                    recommended=False,
                ),
            ],
            image=[
                CatalogModelItem(
                    id="google/gemini-nano-banana-3",
                    name="Nano Banana 3",
                    provider="openrouter",
                    modality="image",
                    pricing_summary="~$0.025 / 1K image",
                    supported_resolutions=["1K", "2K", "4K", "8K"],
                    supported_aspect_ratios=[
                        "16:9",
                        "1:1",
                        "9:16",
                        "4:5",
                        "3:4",
                        "4:3",
                        "21:9",
                    ],
                    supported_backgrounds=["auto", "opaque", "transparent"],
                    supported_output_formats=["png", "jpeg", "webp"],
                    supports_seed=True,
                    supports_negative_prompt=True,
                    recommended=True,
                )
            ],
            video=[
                CatalogModelItem(
                    id="google/gemini-omni-1.2-flash",
                    name="Google Omni 1.2 Flash",
                    provider="openrouter",
                    modality="video",
                    pricing_summary="$0.070/s @ 720p (~$0.28 / 4s)",
                    supported_resolutions=["360p", "720p", "1080p", "4K"],
                    supported_aspect_ratios=["16:9", "9:16"],
                    supported_durations=[3, 4, 6, 8, 10, 15],
                    supported_fps=[24, 30, 60],
                    has_native_audio=True,
                    supports_audio_toggle=False,
                    supports_seed=True,
                    supports_negative_prompt=True,
                    recommended=True,
                )
            ],
        )


@dataclass
class _FakeInterrupt:
    value: dict[str, Any]


class _ControllableStudioGraph:
    """Deterministic offline LangGraph supporting normal, streaming, resumed, blocked, and cap."""

    def __init__(
        self,
        thread_id: str,
        cfg: CampaignConfig,
        drafts_dir: Path,
        tracker: Any,
        *,
        resume_next_node: str | None = None,
        executed_nodes_log: dict[str, list[str]] | None = None,
    ) -> None:
        self._thread_id = thread_id
        self._cfg = cfg
        self._drafts_dir = drafts_dir
        self._tracker = tracker
        self._stage = "resumed_checkpoint" if resume_next_node else "start"
        self._resume_next_node = resume_next_node
        self._executed_nodes_log = executed_nodes_log
        self._demand = ""
        self._selected_title = "Why Calm AI Studios Win on X"
        self._pause_for_topic = cfg.pause_for_topic

    def _record_executed(self, node: str) -> None:
        if self._executed_nodes_log is not None:
            self._executed_nodes_log.setdefault(self._thread_id, []).append(node)

    async def _stream_live_thinking_demo(self) -> None:
        """Emit realistic live LLM thinking deltas, tool calls, and degraded X-search events."""
        # Brief delay so browser attaches WebSocket before live frames stream
        await asyncio.sleep(0.35)
        emit_activity(
            "llm_start",
            "Calling Gemini 4 Neon (scout)",
            node="scout",
            meta={
                "model": self._cfg.reasoning_model,
                "provider": self._cfg.provider,
                "thinking_level": self._cfg.thinking_level,
                "agent": "scout",
            },
        )
        emit_activity(
            "tool_call",
            "Searching X: obsidian gold ai studio",
            node="scout",
            detail="Querying X recent search endpoint",
            meta={"tool": "x_search"},
        )
        await asyncio.sleep(0.25)
        emit_activity(
            "tool_result",
            "X live search auth failed (401)",
            node="scout",
            detail="Falling back to model-estimated trend signals",
            meta={
                "tool": "x_search",
                "x_search_degraded": True,
                "status_code": 401,
                "latency_ms": 145,
            },
        )
        chunks = [
            "Evaluating creator workflow friction across noisy multi-tab AI tools... ",
            "Synthesizing high-signal X thread hooks under 280 characters... ",
            "Cross-checking Obsidian & Gold visual pacing and rubric alignment.",
        ]
        for chunk in chunks:
            emit_activity(
                "thinking_delta",
                "Reasoning",
                node="scout",
                delta=chunk,
            )
            await asyncio.sleep(0.75)

        self._tracker.record_call(
            thread_id=self._thread_id,
            agent="scout",
            cost_usd=0.0042,
            model=self._cfg.reasoning_model,
            modality="text",
        )
        emit_activity(
            "llm_done",
            "Completed scout reasoning",
            node="scout",
            meta={
                "model": self._cfg.reasoning_model,
                "provider": self._cfg.provider,
                "latency_ms": 820,
                "cost_usd": 0.0042,
                "reasoning_tokens": 310,
                "streamed": True,
            },
        )
        # Hold scout open briefly after llm_done so E2E verifies zero WS polling before node_end
        await asyncio.sleep(0.8)

    async def _stream_resumed_writer_pipeline(self) -> AsyncIterator[dict[str, object]]:
        """Resume directly from saved researcher checkpoint into writer -> review."""
        self._stage = "awaiting_review"
        self._resume_next_node = None
        await asyncio.sleep(0.35)
        emit_activity(
            "activity",
            "Drafting resumed X thread from saved researcher checkpoint",
            node="writer",
            detail="Skipping completed scout, angle, and research stages",
        )
        emit_activity(
            "llm_start",
            "Calling Gemini 4 Neon (writer)",
            node="writer",
            meta={
                "model": self._cfg.reasoning_model,
                "provider": self._cfg.provider,
                "thinking_level": self._cfg.thinking_level,
                "agent": "writer",
            },
        )
        for delta in (
            "Loaded persisted research brief from SQLite checkpoint... ",
            "Crafting sharp resumed thread opening with zero repeated research tokens.",
        ):
            emit_activity("thinking_delta", "Writer reasoning", node="writer", delta=delta)
            await asyncio.sleep(0.35)

        self._record_executed("writer")
        self._tracker.record_call(
            thread_id=self._thread_id,
            agent="writer",
            cost_usd=0.011,
            model=self._cfg.reasoning_model,
            modality="text",
        )
        emit_activity(
            "llm_done",
            "Completed resumed writer draft",
            node="writer",
            meta={
                "model": self._cfg.reasoning_model,
                "latency_ms": 640,
                "cost_usd": 0.011,
                "streamed": True,
            },
        )

        resumed_posts = [
            "Resumed seamlessly from the researcher checkpoint — zero wasted tokens.",
            "Every prior signal and citation stayed intact across the server restart.",
            "One brushed-gold click picked up right at the writer node.",
        ]
        yield {
            "writer": {
                "current_draft": {
                    "draft_markdown": "\n\n".join(resumed_posts),
                    "x_thread": {
                        "thread_posts": resumed_posts,
                        "hashtags": ["#BuildInPublic"],
                        "media_attachments": [],
                    },
                    "confidence_score": 0.95,
                }
            }
        }
        self._record_executed("critic")
        yield {
            "critic": {
                "critic_history": [
                    {
                        "iteration": 1,
                        "overall_score": 92.0,
                        "weighted_average": 92.0,
                        "quality_band": "green",
                        "delta_vs_previous": 5.0,
                        "rubric": [
                            {
                                "dimension": "engagement_potential",
                                "weight": 0.25,
                                "score": 93.0,
                                "rationale": "Crisp checkpoint-resumed hook.",
                            }
                        ],
                        "revise_suggestions": [],
                        "factual_accuracy_pct": 100.0,
                    }
                ]
            }
        }
        self._record_executed("safety")
        yield {
            "safety": {
                "safety_report": {
                    "passed": True,
                    "risk_score": 0.02,
                    "recommended_action": "approve",
                    "flags": [],
                }
            }
        }
        yield {
            "__interrupt__": (
                _FakeInterrupt(
                    value={
                        "kind": "human_review",
                        "critic_score": 92.0,
                        "platform": "x",
                        "idempotency_key": f"{self._thread_id}:human:resumed",
                    }
                ),
            )
        }

    async def _stream_draft_and_review(
        self,
        input_data: object,
        step_delay: float,
    ) -> AsyncIterator[dict[str, object]]:
        """Stream writer, editor, visual, critic, safety, and human_review interrupt."""
        self._stage = "awaiting_review"
        resume_val = getattr(input_data, "resume", None)
        if isinstance(resume_val, dict) and resume_val.get("custom_title"):
            self._selected_title = str(resume_val["custom_title"])
        elif resume_val is not None and getattr(resume_val, "custom_title", None):
            self._selected_title = str(resume_val.custom_title)

        images_dir = self._drafts_dir / "images"
        images_dir.mkdir(parents=True, exist_ok=True)
        img_id = str(uuid4())
        img_path = images_dir / f"{img_id}.png"
        img_path.write_bytes(_make_png_bytes((29, 155, 240)))

        # v1 draft from writer
        await asyncio.sleep(step_delay)
        self._tracker.record_call(
            thread_id=self._thread_id,
            agent="writer",
            cost_usd=0.012,
            model=self._cfg.reasoning_model,
            modality="text",
        )
        v1_posts = [
            f"{self._selected_title}: generic draft opening for X creators.",
            "Old tools scatter drafts across spreadsheets and noisy panels.",
            "Put writers back in control with inline editing.",
        ]
        yield {
            "writer": {
                "current_draft": {
                    "draft_markdown": "\n\n".join(v1_posts),
                    "x_thread": {
                        "thread_posts": v1_posts,
                        "hashtags": ["#BuildInPublic"],
                        "media_attachments": [f"file://{img_path}"],
                    },
                    "confidence_score": 0.88,
                }
            }
        }

        # v2 refined draft from editor so Version Diff (2) shows real <ins>/<del>!
        await asyncio.sleep(step_delay)
        self._tracker.record_call(
            thread_id=self._thread_id,
            agent="editor",
            cost_usd=0.008,
            model=self._cfg.reasoning_model,
            modality="text",
        )
        v2_posts = [
            f"{self._selected_title}: sharp studio opening built for X creators.",
            "Calm single-canvas studios replace noisy dashboards and speed shipping.",
            "Keep humans in the driver's seat so every thread sounds authentic.",
        ]
        yield {
            "editor": {
                "current_draft": {
                    "draft_markdown": "\n\n".join(v2_posts),
                    "x_thread": {
                        "thread_posts": v2_posts,
                        "hashtags": ["#BuildInPublic", "#AI"],
                        "media_attachments": [f"file://{img_path}"],
                    },
                    "confidence_score": 0.94,
                }
            }
        }

        # Visual asset
        await asyncio.sleep(step_delay)
        self._tracker.record_call(
            thread_id=self._thread_id,
            agent="visual_artist",
            cost_usd=0.025,
            model=self._cfg.image_model,
            modality="image",
        )
        yield {
            "visual": {
                "visual_assets": {
                    "assets": [
                        {
                            "asset_id": img_id,
                            "kind": "image",
                            "uri": f"file://{img_path}",
                            "mime_type": "image/png",
                            "width_px": 640,
                            "height_px": 360,
                            "prompt": "Minimal editorial obsidian graphic for X studio",
                            "provider": f"openrouter/{self._cfg.image_model}",
                            "cost_usd": 0.025,
                            "attached_tweet_index": 0,
                        }
                    ]
                }
            }
        }

        # Critic score & rubric
        await asyncio.sleep(step_delay)
        yield {
            "critic": {
                "critic_history": [
                    {
                        "iteration": 1,
                        "overall_score": 92.0,
                        "weighted_average": 92.0,
                        "quality_band": "green",
                        "delta_vs_previous": 7.0,
                        "rubric": [
                            {
                                "dimension": "engagement_potential",
                                "weight": 0.25,
                                "score": 94.0,
                                "rationale": "Strong hook.",
                            },
                            {
                                "dimension": "clarity_readability",
                                "weight": 0.20,
                                "score": 90.0,
                                "rationale": "Crisp sentences.",
                            },
                        ],
                        "revise_suggestions": ["Include a concrete speed benchmark."],
                        "factual_accuracy_pct": 100.0,
                    }
                ]
            }
        }

        # Safety verdict (blocked if SAFETY_BLOCK trigger present)
        safety_blocked = "SAFETY_BLOCK" in self._demand
        yield {
            "safety": {
                "safety_report": {
                    "passed": not safety_blocked,
                    "risk_score": 0.92 if safety_blocked else 0.03,
                    "recommended_action": "block" if safety_blocked else "approve",
                    "flags": (
                        [
                            {
                                "category": "x_policy",
                                "severity": "high",
                                "description": "Triggered safety block gate in E2E test",
                                "source_text_snippet": "SAFETY_BLOCK",
                                "confidence": 0.99,
                            }
                        ]
                        if safety_blocked
                        else []
                    ),
                }
            }
        }

        yield {
            "__interrupt__": (
                _FakeInterrupt(
                    value={
                        "kind": "human_review",
                        "critic_score": 92.0,
                        "platform": "x",
                        "idempotency_key": f"{self._thread_id}:human:1",
                    }
                ),
            )
        }

    async def astream(
        self,
        input_data: object,
        config: dict[str, object] | None = None,
        *,
        stream_mode: str = "updates",
    ) -> AsyncIterator[dict[str, object]]:
        _ = (config, stream_mode)
        if input_data is None and self._stage == "resumed_checkpoint":
            async for chunk in self._stream_resumed_writer_pipeline():
                yield chunk
            return

        if isinstance(input_data, dict) and input_data.get("user_demand"):
            self._demand = str(input_data["user_demand"])

        live_stream_mode = "LIVE_STREAM_THINK" in self._demand
        slow_mode = "WS_SLOW" in self._demand
        step_delay = 0.14 if slow_mode else 0.015

        if "BUDGET_CAP" in self._demand:
            await asyncio.sleep(0.03)
            raise BudgetExceededError(
                ErrorEnvelope(
                    code="budget.exceeded",
                    message="Global $5.00 budget cap reached for this studio run",
                    severity="high",
                    retryable=False,
                    occurred_at=datetime.now(UTC),
                )
            )

        if self._stage == "start":
            if live_stream_mode:
                await self._stream_live_thinking_demo()
            else:
                await asyncio.sleep(step_delay)
                self._tracker.record_call(
                    thread_id=self._thread_id,
                    agent="scout",
                    cost_usd=0.004,
                    model=self._cfg.reasoning_model,
                    modality="text",
                )
            self._record_executed("scout")
            yield {
                "scout": {
                    "signals": [
                        {
                            "keyword": "Calm AI Studios",
                            "platform": "x",
                            "virality_score": 0.92,
                            "sentiment_score": 0.72,
                            "sample_posts": ["Creators love single-canvas X studios."],
                        }
                    ]
                }
            }
            if self._pause_for_topic:
                self._stage = "awaiting_topic"
                alternatives = [
                    {
                        "title": "Why Calm AI Studios Win on X",
                        "angle": "Creators want one quiet canvas, not 12 dashboards.",
                        "rationale": "Resonates strongly with indie founders on X.",
                        "virality_score": 0.91,
                        "mood_alignment": 0.85,
                        "projected_engagement": 15200.0,
                        "citations": [
                            {
                                "url": "https://x.com/search?q=calm+ai+studio",
                                "title": "X Creator Canvas Study",
                                "snippet": "Minimal editing canvases double completion rates.",
                                "source_type": "x",
                            }
                        ],
                    },
                    {
                        "title": "The $5 Multimodal X Stack",
                        "angle": "Gemini 4 Neon + Nano Banana 3 + Omni 1.2 Flash under $5.",
                        "rationale": "Transparent cost economics earn bookmarks.",
                        "virality_score": 0.86,
                        "mood_alignment": 0.78,
                        "projected_engagement": 12400.0,
                        "citations": [],
                    },
                    {
                        "title": "Human-in-the-Loop Beats Autopilot",
                        "angle": "Inline human control keeps your voice sharp on X.",
                        "rationale": "Contrarian thesis drives replies.",
                        "virality_score": 0.81,
                        "mood_alignment": 0.69,
                        "projected_engagement": 9800.0,
                        "citations": [],
                    },
                ]
                yield {
                    "__interrupt__": (
                        _FakeInterrupt(
                            value={
                                "kind": "topic_selection",
                                "alternatives": alternatives,
                                "idempotency_key": f"{self._thread_id}:topic:0",
                            }
                        ),
                    )
                }
                return
            self._stage = "awaiting_topic"

        if self._stage == "awaiting_topic":
            async for chunk in self._stream_draft_and_review(input_data, step_delay):
                yield chunk
            return

        self._stage = "approved"
        yield {"human": {"human_approved": True}}

    async def aget_state(self, config: dict[str, object]) -> object:
        _ = config
        if self._resume_next_node:
            return SimpleNamespace(values={}, tasks=(), next=(self._resume_next_node,))
        return SimpleNamespace(values={}, tasks=(), next=())


@dataclass
class _StudioServerHandle:
    base_url: str
    manager: CampaignManager
    catalog: _FakeModelCatalogService
    executed_nodes: dict[str, list[str]]
    regen_requests: list[RegenerateMediaRequest]


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _build_fake_media_callbacks(
    manager_ref: list[CampaignManager],
    regen_requests: list[RegenerateMediaRequest],
) -> tuple[Any, Any]:
    """Build deterministic offline image and video regeneration callbacks."""

    async def _fake_image_gen(
        req: RegenerateMediaRequest,
        thread_id: str,
        target_drafts: Path,
    ) -> MediaAssetItem:
        regen_requests.append(req)
        manager_ref[0].cost_tracker.record_call(
            thread_id=thread_id,
            agent="visual_artist",
            cost_usd=0.025,
            model="google/gemini-nano-banana-3",
            modality="image",
        )
        images_dir = target_drafts / "images"
        images_dir.mkdir(parents=True, exist_ok=True)
        asset_id = req.asset_id or str(uuid4())
        fmt = req.image_output_format or req.output_format or "png"
        ext = "jpg" if fmt == "jpeg" else fmt
        mime_map = {"png": "image/png", "jpeg": "image/jpeg", "webp": "image/webp"}
        filename = f"{asset_id}_regen.{ext}"
        (images_dir / filename).write_bytes(_make_png_bytes((16, 185, 129)))
        return MediaAssetItem(
            asset_id=asset_id,
            kind="image",
            url=f"/api/media/images/{filename}",
            filename=filename,
            mime_type=mime_map.get(fmt, "image/png"),
            width_px=640,
            height_px=360,
            prompt=req.prompt,
            style=req.style,
            resolution=req.image_resolution or req.resolution or "1K",
            aspect_ratio=req.image_aspect_ratio or req.aspect_ratio,
            output_format=fmt,
            seed=req.image_seed if req.image_seed is not None else req.seed,
            provider="openrouter/google/gemini-nano-banana-3",
            cost_usd=0.025,
            attached_tweet_index=req.attached_tweet_index,
        )

    async def _fake_video_gen(
        req: RegenerateMediaRequest,
        thread_id: str,
        target_drafts: Path,
    ) -> MediaAssetItem:
        regen_requests.append(req)
        dur = float(req.video_duration_s or req.duration_s or 4)
        res = req.video_resolution or req.resolution or "720p"
        fps = req.video_fps or req.fps or 24
        has_audio = (
            req.video_generate_audio
            if req.video_generate_audio is not None
            else (req.generate_audio if req.generate_audio is not None else True)
        )
        manager_ref[0].cost_tracker.record_call(
            thread_id=thread_id,
            agent="visual_artist",
            cost_usd=0.28,
            model="google/gemini-omni-1.2-flash",
            modality="video",
        )
        videos_dir = target_drafts / "videos"
        videos_dir.mkdir(parents=True, exist_ok=True)
        asset_id = req.asset_id or str(uuid4())
        filename = f"{asset_id}_omni.mp4"
        (videos_dir / filename).write_bytes(_make_valid_mp4_bytes())
        return MediaAssetItem(
            asset_id=asset_id,
            kind="video",
            url=f"/api/media/videos/{filename}",
            filename=filename,
            mime_type="video/mp4",
            width_px=1280,
            height_px=720,
            duration_s=dur,
            prompt=req.prompt,
            style=req.style,
            resolution=res,
            aspect_ratio=req.video_aspect_ratio or req.aspect_ratio,
            fps=fps,
            has_audio=has_audio,
            seed=req.video_seed if req.video_seed is not None else req.seed,
            provider="openrouter/google/gemini-omni-1.2-flash",
            cost_usd=0.28,
            attached_tweet_index=req.attached_tweet_index,
        )

    return _fake_image_gen, _fake_video_gen


def _start_studio_server(
    tmp_path: Path,
    *,
    env_status: tuple[bool, bool, bool] = (True, True, False),
    resume_next_by_thread: dict[str, str] | None = None,
    safety_evaluator: Any = None,
    x_http_client: httpx.AsyncClient | None = None,
) -> tuple[_StudioServerHandle, uvicorn.Server, threading.Thread]:
    drafts_dir = tmp_path / "drafts"
    drafts_dir.mkdir(parents=True, exist_ok=True)
    catalog = _FakeModelCatalogService()
    executed_nodes: dict[str, list[str]] = {}
    regen_requests: list[RegenerateMediaRequest] = []
    resume_map = dict(resume_next_by_thread or {})

    manager_ref: list[CampaignManager] = []

    def _graph_factory(
        thread_id: str,
        cfg: CampaignConfig,
        _checkpointer: object,
    ) -> _ControllableStudioGraph:
        return _ControllableStudioGraph(
            thread_id,
            cfg,
            drafts_dir,
            manager_ref[0].cost_tracker,
            resume_next_node=resume_map.get(thread_id),
            executed_nodes_log=executed_nodes,
        )

    async def _fake_polish(
        posts: list[str],
        instruction: str,
        tweet_index: int | None,
        thread_id: str,
    ) -> list[str]:
        manager_ref[0].cost_tracker.record_call(
            thread_id=thread_id,
            agent="editor",
            cost_usd=0.003,
            model="google/gemini-4-neon",
            modality="text",
        )
        updated = list(posts)
        if tweet_index is not None and 0 <= tweet_index < len(updated):
            updated[tweet_index] = f"Targeted[{instruction}]: {updated[tweet_index]}"[:270]
        elif updated:
            updated[0] = f"HookPolished[{instruction}]: {updated[0]}"[:270]
        return updated

    _fake_image_gen, _fake_video_gen = _build_fake_media_callbacks(manager_ref, regen_requests)

    async def _fake_x_publish(
        campaign: CampaignDetail,
        dry_run: bool,
        idempotency_key: str,
    ) -> PublishReceiptItem:
        posts = campaign.x_thread.posts if campaign.x_thread else ["post"]
        tweet_ids = [str(1900000000000000777 + idx) for idx in range(max(1, len(posts)))]
        tweet_urls = [f"https://x.com/openxagent/status/{tid}" for tid in tweet_ids]
        return PublishReceiptItem(
            platform="x",
            external_id="dry-run-ok" if dry_run else tweet_ids[0],
            url=None if dry_run else tweet_urls[0],
            status="dry_run_ok" if dry_run else "published",
            dry_run=dry_run,
            idempotency_key=idempotency_key,
            published_at=utc_now_iso(),
            tweet_urls=[] if dry_run else tweet_urls,
        )

    manager = CampaignManager(
        campaigns_db_path=tmp_path / "campaigns.sqlite",
        checkpoints_db_path=tmp_path / "checkpoints.sqlite",
        cost_ledger_db_path=tmp_path / "cost_ledger.sqlite",
        drafts_dir=drafts_dir,
        x_token_store_path=tmp_path / "x_tokens.sqlite",
        global_budget_cap_usd=5.0,
        catalog_service=catalog,
        graph_factory=_graph_factory,
        polish_fn=_fake_polish,
        image_generator=_fake_image_gen,
        video_generator=_fake_video_gen,
        x_publish_fn=_fake_x_publish,
        safety_evaluator=safety_evaluator,
        env_status_fn=lambda: env_status,
        x_http_client=x_http_client,
    )
    manager_ref.append(manager)
    app = create_app(manager=manager, catalog_service=catalog, static_dir=STATIC_DIR)
    port = _find_free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline and not server.started:
        time.sleep(0.05)
    assert server.started, "Uvicorn human E2E server failed to start within 10s"

    return (
        _StudioServerHandle(
            f"http://127.0.0.1:{port}",
            manager,
            catalog,
            executed_nodes,
            regen_requests,
        ),
        server,
        thread,
    )


@pytest.fixture(scope="module")
def human_studio_server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[_StudioServerHandle]:
    """Module-scoped real Uvicorn + compiled React SPA server for fast 21-scenario E2E."""
    root = tmp_path_factory.mktemp("human_studio")
    handle, server, thread = _start_studio_server(root, env_status=(True, True, False))
    yield handle
    server.should_exit = True
    thread.join(timeout=5.0)


# ---------------------------------------------------------------------------
# HumanActor: genuine human mouse & keyboard driver + strict error guard
# ---------------------------------------------------------------------------


class HumanActor:
    """Drives Playwright strictly via realistic human clicks, hover, and keystrokes."""

    def __init__(self, page: Any) -> None:
        self.page = page
        self.page_errors: list[str] = []
        self.console_errors: list[str] = []
        self.server_5xx: list[str] = []

        page.on("pageerror", lambda err: self.page_errors.append(str(err)))
        page.on(
            "console",
            lambda msg: self.console_errors.append(msg.text) if msg.type == "error" else None,
        )
        page.on(
            "response",
            lambda resp: (
                self.server_5xx.append(f"{resp.status} {resp.url}") if resp.status >= 500 else None
            ),
        )

    def hover_and_click(self, locator: Any) -> None:
        """Move pointer onto element and click without ever using force=True."""
        locator.scroll_into_view_if_needed()
        locator.hover()
        locator.click()

    def type_into(self, locator: Any, text: str, *, delay_ms: int = 4) -> None:
        """Focus a text control via click and type realistic keystrokes."""
        self.hover_and_click(locator)
        locator.press_sequentially(text, delay=delay_ms)

    def clear_and_type(self, locator: Any, text: str, *, delay_ms: int = 3) -> None:
        """Select all with Ctrl/Cmd+A, Backspace, and type replacement text."""
        self.hover_and_click(locator)
        self.page.keyboard.press("ControlOrMeta+a")
        self.page.keyboard.press("Backspace")
        locator.press_sequentially(text, delay=delay_ms)

    def assert_clean_session(self) -> None:
        """Fail loudly if any uncaught exception, console error, or 5xx occurred."""
        assert self.page_errors == [], f"Uncaught page errors: {self.page_errors}"
        assert self.console_errors == [], f"Browser console errors: {self.console_errors}"
        assert self.server_5xx == [], f"HTTP 5xx responses observed: {self.server_5xx}"


@pytest.fixture(scope="module")
def playwright_browser() -> Iterator[Any]:
    """Launch a single Chromium browser instance shared across the 21 human scenarios."""
    from playwright.sync_api import Error as PlaywrightError, sync_playwright

    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(headless=True)
        except PlaywrightError as exc:
            pytest.skip(f"Playwright Chromium not available: {exc}")
        yield browser
        browser.close()


def _stub_external_fonts(page: Any) -> None:
    """Fulfill external Google Fonts requests offline so console stays 100% clean."""
    page.route(
        "https://fonts.googleapis.com/**",
        lambda route: route.fulfill(status=200, content_type="text/css", body=""),
    )
    page.route(
        "https://fonts.gstatic.com/**",
        lambda route: route.fulfill(status=200, content_type="font/woff2", body=b""),
    )


@pytest.fixture
def human_page(playwright_browser: Any) -> Iterator[tuple[Any, HumanActor]]:
    """Fresh isolated browser context + page + strict HumanActor guard per scenario."""
    context = playwright_browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    _stub_external_fonts(page)
    actor = HumanActor(page)
    yield page, actor
    actor.assert_clean_session()
    context.close()


def _seed_interrupted_campaign(resume_root: Path, thread_id: str) -> None:
    """Seed a 'running' campaign in SQLite so startup() recovers it to 'interrupted'."""
    now = utc_now_iso()

    async def _seed_row() -> None:
        seeder = CampaignManager(
            campaigns_db_path=resume_root / "campaigns.sqlite",
            checkpoints_db_path=resume_root / "checkpoints.sqlite",
            cost_ledger_db_path=resume_root / "cost_ledger.sqlite",
            drafts_dir=resume_root / "drafts",
            global_budget_cap_usd=5.0,
        )
        await seeder.startup()
        seeder.cost_tracker.record_call(
            thread_id=thread_id,
            agent="researcher",
            cost_usd=0.0185,
            model="google/gemini-4-neon",
            modality="text",
        )
        seeded = CampaignDetail(
            thread_id=thread_id,
            demand="Resume checkpoint test after researcher node",
            mode="thread",
            status="running",
            active_node="writer",
            last_completed_node="researcher",
            selected_topic=TopicAlternativeItem(
                index=0,
                title="Obsidian Checkpoint Recovery on X",
                angle="Never lose half a pipeline to a server restart.",
                virality_score=0.9,
                mood_alignment=0.8,
            ),
            created_at=now,
            updated_at=now,
            cost=CampaignCostDetail(total_usd=0.0185, cap_usd=5.0, call_count=1),
        )
        await seeder._persist_campaign(seeded)
        await seeder.shutdown()

    seed_err: list[BaseException] = []

    def _run_seed_in_thread() -> None:
        try:
            asyncio.run(_seed_row())
        except BaseException as exc:  # pragma: no cover - surfaced below
            seed_err.append(exc)

    seed_thread = threading.Thread(target=_run_seed_in_thread)
    seed_thread.start()
    seed_thread.join(timeout=10.0)
    assert not seed_err, f"Failed seeding interrupted campaign: {seed_err[0]}"


def _seed_global_capped_campaign(cap_root: Path, thread_id: str) -> None:
    """Seed a globally capped studio ledger ($5.26 >= $5.00) and a capped campaign."""
    now = utc_now_iso()

    async def _seed_row() -> None:
        seeder = CampaignManager(
            campaigns_db_path=cap_root / "campaigns.sqlite",
            checkpoints_db_path=cap_root / "checkpoints.sqlite",
            cost_ledger_db_path=cap_root / "cost_ledger.sqlite",
            drafts_dir=cap_root / "drafts",
            global_budget_cap_usd=5.0,
        )
        await seeder.startup()
        seeder.cost_tracker.record_call(
            thread_id="camp_prior_spend",
            agent="writer",
            cost_usd=4.84,
            model="google/gemini-4-neon",
            modality="text",
        )
        with suppress(BudgetExceededError):
            seeder.cost_tracker.record_call(
                thread_id=thread_id,
                agent="researcher",
                cost_usd=0.42,
                model="google/gemini-4-neon",
                modality="text",
            )
        seeded = CampaignDetail(
            thread_id=thread_id,
            demand="Global cap recovery test campaign",
            mode="thread",
            status="capped",
            active_node="writer",
            last_completed_node="researcher",
            selected_topic=TopicAlternativeItem(
                index=0,
                title="Global Cap Checkpoint Recovery on X",
                angle="Raise the studio cap inline and continue right from writer.",
                virality_score=0.91,
                mood_alignment=0.84,
            ),
            created_at=now,
            updated_at=now,
            cost=CampaignCostDetail(total_usd=0.42, cap_usd=5.0, call_count=1),
            error="Global $5.00 budget cap reached ($5.26 / $5.00). Raise cap to resume.",
        )
        await seeder._persist_campaign(seeded)
        await seeder.shutdown()

    seed_err: list[BaseException] = []

    def _run_seed_in_thread() -> None:
        try:
            asyncio.run(_seed_row())
        except BaseException as exc:  # pragma: no cover - surfaced below
            seed_err.append(exc)

    seed_thread = threading.Thread(target=_run_seed_in_thread)
    seed_thread.start()
    seed_thread.join(timeout=10.0)
    assert not seed_err, f"Failed seeding globally capped campaign: {seed_err[0]}"


def _seed_capped_draft_campaign(cap_root: Path, thread_id: str) -> None:
    """Seed a capped campaign that already has a generated X thread but safety=None."""
    now = utc_now_iso()

    async def _seed_row() -> None:
        seeder = CampaignManager(
            campaigns_db_path=cap_root / "campaigns.sqlite",
            checkpoints_db_path=cap_root / "checkpoints.sqlite",
            cost_ledger_db_path=cap_root / "cost_ledger.sqlite",
            drafts_dir=cap_root / "drafts",
            global_budget_cap_usd=5.0,
        )
        await seeder.startup()
        seeder.cost_tracker.record_call(
            thread_id=thread_id,
            agent="writer",
            cost_usd=4.55,
            model="google/gemini-4-neon",
            modality="text",
        )
        posts = [
            "Obsidian & Brushed Gold keeps creators focused on writing crisp X threads.",
            "Every draft passes on-demand safety verification before human approval unlocks X.",
            "Zero surprise 409 errors — clear publish gates from draft to dry-run.",
        ]
        seeded = CampaignDetail(
            thread_id=thread_id,
            demand="Capped draft waiting for on-demand safety and human approval",
            mode="thread",
            status="capped",
            active_node="editor",
            last_completed_node="writer",
            human_approved=False,
            selected_topic=TopicAlternativeItem(
                index=0,
                title="Honest Publish Gates for X Creators",
                angle="Run safety automatically on Approve so capped drafts ship cleanly.",
                virality_score=0.92,
                mood_alignment=0.86,
            ),
            x_thread=XThreadDetail(posts=posts, hashtags=["#BuildInPublic", "#AI"]),
            draft_markdown="\n\n".join(posts),
            safety=None,
            created_at=now,
            updated_at=now,
            cost=CampaignCostDetail(total_usd=4.55, cap_usd=5.0, call_count=1),
            error="Campaign budget cap paused before editor & safety completed.",
        )
        await seeder._persist_campaign(seeded)
        await seeder.shutdown()

    seed_err: list[BaseException] = []

    def _run_seed_in_thread() -> None:
        try:
            asyncio.run(_seed_row())
        except BaseException as exc:  # pragma: no cover - surfaced below
            seed_err.append(exc)

    seed_thread = threading.Thread(target=_run_seed_in_thread)
    seed_thread.start()
    seed_thread.join(timeout=10.0)
    assert not seed_err, f"Failed seeding capped draft campaign: {seed_err[0]}"


def _verify_awaiting_review_approval_flow(
    page: Any,
    actor: HumanActor,
    expect: Any,
    base_url: str,
) -> None:
    """Verify explicit Human Review & Approval card on an awaiting_review campaign."""
    _launch_to_composer(
        page,
        actor,
        expect,
        base_url,
        "Explicit human approval widget verification on awaiting_review",
    )

    review_card = page.get_by_test_id("human-review-card")
    expect(review_card).to_be_visible()
    expect(review_card).to_contain_text("Human Review & Approval")
    expect(review_card).to_contain_text("Approval Required")

    gates = page.get_by_test_id("publish-gates")
    expect(gates).to_contain_text("Safety: Passed")
    expect(gates).to_contain_text("Needs Approval")

    approve_btn = page.get_by_test_id("approve-draft-btn")
    revise_btn = page.get_by_test_id("request-revision-btn")
    reject_btn = page.get_by_test_id("reject-draft-btn")
    expect(approve_btn).to_be_visible()
    expect(approve_btn).to_contain_text("Approve Draft")
    expect(revise_btn).to_be_visible()
    expect(reject_btn).to_be_visible()

    # Toggle inline revision feedback box open and closed
    actor.hover_and_click(revise_btn)
    expect(page.get_by_test_id("revision-feedback-input")).to_be_visible()
    expect(page.get_by_test_id("revision-submit-btn")).to_be_visible()
    actor.hover_and_click(revise_btn)
    expect(page.get_by_test_id("revision-feedback-input")).to_be_hidden()

    # Explicitly approve draft -> human-approved-badge appears -> Dry-Run publish succeeds
    with page.expect_response(
        lambda resp: "/review" in resp.url and resp.request.method == "POST"
    ) as review_resp_info:
        actor.hover_and_click(approve_btn)
    assert review_resp_info.value.status == 200

    expect(page.get_by_test_id("human-approved-badge")).to_be_visible(timeout=6_000)
    expect(approve_btn).to_have_count(0)

    with page.expect_response(
        lambda resp: "/publish" in resp.url and resp.request.method == "POST"
    ) as pub_resp_info:
        actor.hover_and_click(page.get_by_test_id("publish-x-btn"))
    assert pub_resp_info.value.status == 200
    expect(page.get_by_test_id("publish-receipt")).to_contain_text(
        "Dry-Run verified", timeout=6_000
    )


def _verify_capped_draft_approval_flow(
    page: Any,
    actor: HumanActor,
    expect: Any,
    *,
    base_url: str,
    capped_tid: str,
    safety_calls: list[str],
) -> None:
    """Verify honest gating on capped draft with safety=None -> Run Safety & Approve -> Dry-Run."""
    conflict_409s: list[str] = []
    page.on(
        "response",
        lambda resp: (
            conflict_409s.append(f"{resp.status} {resp.url}") if resp.status == 409 else None
        ),
    )

    page.goto(base_url, wait_until="networkidle")
    row = page.get_by_test_id(f"sidebar-campaign-{capped_tid}")
    expect(row).to_be_visible(timeout=8_000)
    actor.hover_and_click(row)

    expect(page.get_by_test_id("x-thread-composer")).to_be_visible(timeout=8_000)
    expect(page.get_by_test_id("human-review-card")).to_be_visible()

    gates = page.get_by_test_id("publish-gates")
    expect(gates).to_contain_text("Safety: Pending")
    expect(gates).to_contain_text("Runs automatically on Approve")
    expect(gates).to_contain_text("Needs Approval")

    approve_btn = page.get_by_test_id("approve-draft-btn")
    expect(approve_btn).to_be_visible()
    expect(approve_btn).to_contain_text("Run Safety & Approve Draft")

    # Publish CTA is honestly disabled with amber-gold hint (zero 409 errors!)
    publish_btn = page.get_by_test_id("publish-x-btn")
    expect(publish_btn).to_be_disabled()
    expect(page.get_by_test_id("publish-gate-hint")).to_contain_text(
        "Approve draft above (runs safety check)"
    )

    # Storyboard view mirrors the same honest gating & compact approve button
    actor.hover_and_click(page.get_by_test_id("tab-storyboard"))
    expect(page.get_by_test_id("storyboard-approval-bar")).to_be_visible()
    expect(page.get_by_test_id("storyboard-approve-btn")).to_contain_text(
        "Run Safety & Approve Draft"
    )
    expect(page.get_by_test_id("storyboard-publish-btn")).to_be_disabled()
    actor.hover_and_click(page.get_by_test_id("tab-composer"))

    # Click Run Safety & Approve Draft -> on-demand safety runs + unlocks publish CTA
    with page.expect_response(
        lambda resp: (
            f"/api/campaigns/{capped_tid}/review" in resp.url and resp.request.method == "POST"
        )
    ) as approve_resp_info:
        actor.hover_and_click(approve_btn)
    assert approve_resp_info.value.status == 200
    assert safety_calls == [capped_tid]

    expect(page.get_by_test_id("human-approved-badge")).to_be_visible(timeout=6_000)
    expect(gates).to_contain_text("Safety: Passed")
    expect(page.get_by_test_id("publish-gate-hint")).to_have_count(0)
    expect(publish_btn).to_be_enabled()

    # Click Verify X Dry-Run -> 200 OK & publish-receipt rendered cleanly
    with page.expect_response(
        lambda resp: (
            f"/api/campaigns/{capped_tid}/publish" in resp.url and resp.request.method == "POST"
        )
    ) as pub_resp_info:
        actor.hover_and_click(publish_btn)
    assert pub_resp_info.value.status == 200
    expect(page.get_by_test_id("publish-receipt")).to_contain_text(
        "Dry-Run verified", timeout=6_000
    )
    assert conflict_409s == [], f"Unexpected 409 Conflict responses: {conflict_409s}"


def _configure_launcher_media_params(page: Any, actor: HumanActor, expect: Any) -> None:
    """Expand Media Parameters in ZenLauncher and select custom image & video settings."""
    actor.hover_and_click(page.get_by_test_id("new-x-post-btn"))
    expect(page.get_by_test_id("media-params-summary")).to_be_visible()
    actor.hover_and_click(page.get_by_test_id("media-params-toggle"))
    expect(page.get_by_test_id("media-params-panel")).to_be_visible()

    actor.hover_and_click(page.get_by_test_id("image-resolution-2K"))
    page.get_by_test_id("image-ratio-select").select_option("4:5")
    actor.hover_and_click(page.get_by_test_id("image-format-webp"))
    expect(page.get_by_test_id("image-quality-slider")).to_be_visible()
    actor.hover_and_click(page.get_by_test_id("image-background-transparent"))
    actor.hover_and_click(page.get_by_test_id("image-style-cinematic"))
    actor.clear_and_type(page.get_by_test_id("image-negative-prompt"), "blurry text watermark")

    actor.hover_and_click(page.get_by_test_id("toggle-video"))
    actor.hover_and_click(page.get_by_test_id("launcher-video-resolution-1080p"))
    actor.hover_and_click(page.get_by_test_id("video-ratio-9:16"))
    actor.hover_and_click(page.get_by_test_id("launcher-video-duration-8"))

    audio_toggle = page.get_by_test_id("video-audio-toggle")
    actor.hover_and_click(audio_toggle)
    expect(audio_toggle).to_have_attribute("aria-checked", "false")
    expect(audio_toggle).to_contain_text("Muted")
    actor.hover_and_click(audio_toggle)
    expect(audio_toggle).to_have_attribute("aria-checked", "true")
    expect(audio_toggle).to_contain_text("With Sound")

    actor.clear_and_type(page.get_by_test_id("video-audio-prompt"), "Synth pulse")
    actor.hover_and_click(page.get_by_test_id("video-fps-30"))
    page.get_by_test_id("video-camera-motion-select").select_option("dolly_in")

    summary = page.get_by_test_id("media-params-summary")
    for token in ("2K", "4:5", "WEBP", "1080p", "8s", "30fps"):
        expect(summary).to_contain_text(token)


def _assert_storyboard_media_param_regen(
    page: Any,
    actor: HumanActor,
    expect: Any,
    regen_requests: list[RegenerateMediaRequest],
) -> None:
    """Tweak per-asset image & video parameters in Storyboard and verify regen payloads."""
    actor.hover_and_click(page.get_by_test_id("tab-storyboard"))
    expect(page.get_by_test_id("storyboard-canvas")).to_be_visible()
    expect(page.get_by_test_id("storyboard-asset-specs")).to_be_visible()

    actor.hover_and_click(page.get_by_test_id("storyboard-params-toggle"))
    expect(page.get_by_test_id("storyboard-params-panel")).to_be_visible()

    actor.hover_and_click(page.get_by_test_id("storyboard-image-resolution-4K"))
    actor.hover_and_click(page.get_by_test_id("storyboard-image-format-jpeg"))
    actor.clear_and_type(page.get_by_test_id("storyboard-negative-prompt"), "no watermark")
    actor.hover_and_click(page.get_by_test_id("storyboard-regenerate-btn"))
    expect(page.get_by_text("Nano Banana 3 image ready")).to_be_visible(timeout=6_000)

    last_img_req = regen_requests[-1]
    assert last_img_req.kind == "image"
    assert last_img_req.image_resolution == "4K"
    assert last_img_req.image_output_format == "jpeg"
    assert last_img_req.image_negative_prompt == "no watermark"
    expect(page.get_by_test_id("storyboard-asset-specs")).to_contain_text("4K")
    expect(page.get_by_test_id("storyboard-asset-specs")).to_contain_text("JPEG")

    actor.hover_and_click(page.get_by_test_id("storyboard-add-video-btn"))
    actor.hover_and_click(page.get_by_test_id("storyboard-video-audio-toggle"))
    actor.hover_and_click(page.get_by_test_id("storyboard-video-fps-60"))
    actor.clear_and_type(page.get_by_test_id("storyboard-video-audio-prompt"), "Ambient drone")
    page.get_by_test_id("storyboard-video-camera-motion").select_option("orbit")
    actor.hover_and_click(page.get_by_test_id("storyboard-regenerate-btn"))
    expect(page.get_by_text("Google Omni 1.2 Flash video ready")).to_be_visible(timeout=6_000)

    last_vid_req = regen_requests[-1]
    assert last_vid_req.kind == "video"
    assert last_vid_req.video_generate_audio is False
    assert last_vid_req.video_fps == 60
    assert last_vid_req.video_audio_prompt == "Ambient drone"
    assert last_vid_req.video_camera_motion == "orbit"
    expect(page.get_by_test_id("storyboard-asset-specs")).to_contain_text("60fps")
    expect(page.get_by_test_id("storyboard-asset-specs")).to_contain_text("Muted")


def _launch_to_composer(
    page: Any,
    actor: HumanActor,
    expect: Any,
    base_url: str,
    demand: str,
    *,
    via_shortcut: bool = False,
    pick_angle_idx: int = 0,
) -> None:
    """Open Studio, launch a campaign with human typing, pick an angle, and await Composer."""
    page.goto(base_url, wait_until="networkidle")
    actor.clear_and_type(page.get_by_test_id("demand-input"), demand)
    if via_shortcut:
        page.keyboard.press("ControlOrMeta+Enter")
    else:
        actor.hover_and_click(page.get_by_test_id("launch-create-btn"))
    expect(page.get_by_test_id("angle-cards-grid")).to_be_visible(timeout=10_000)
    actor.hover_and_click(page.get_by_test_id(f"select-angle-btn-{pick_angle_idx}"))
    expect(page.get_by_test_id("x-thread-composer")).to_be_visible(timeout=10_000)


def _clear_x_env_vars(monkeypatch: pytest.MonkeyPatch) -> None:
    """Clear X credential env vars so X Connect E2E scenarios are deterministic."""
    for env_key in (
        "OPENXAGENT_X_API_KEY",
        "OPENXAGENT_X_API_SECRET",
        "OPENXAGENT_X_ACCESS_TOKEN",
        "OPENXAGENT_X_ACCESS_TOKEN_SECRET",
        "OPENXAGENT_X_ACCESS_SECRET",
        "OPENXAGENT_X_OAUTH2_CLIENT_ID",
        "OPENXAGENT_X_OAUTH2_CLIENT_SECRET",
        "OPENXAGENT_X_OAUTH2_ACCESS_TOKEN",
        "OPENXAGENT_X_OAUTH2_REFRESH_TOKEN",
        "X_API_KEY",
        "X_API_SECRET",
        "X_ACCESS_TOKEN",
        "X_ACCESS_TOKEN_SECRET",
        "X_ACCESS_SECRET",
        "X_OAUTH2_CLIENT_ID",
        "X_OAUTH2_CLIENT_SECRET",
        "X_OAUTH2_ACCESS_TOKEN",
        "X_OAUTH2_REFRESH_TOKEN",
    ):
        monkeypatch.delenv(env_key, raising=False)


def _assert_no_external_loopback_hosts(text: str) -> None:
    """Assert third-party loopback domains never appear anywhere in XConnectModal."""
    lowered = text.lower()
    for blocked_host in ("lvh", "localtest"):
        assert f"{blocked_host}.me" not in lowered


def _verify_x_connect_modal_tabs_and_unconfigured_verify(
    page: Any,
    actor: HumanActor,
    expect: Any,
) -> None:
    """Open XConnectModal, verify Direct Keys default tab, OAuth 2.0 tab, & POST /api/x/verify."""
    expect(page.get_by_test_id("sidebar-x-status-btn")).to_contain_text("Connect X")
    connect_btn = page.get_by_test_id("connect-x-btn")
    expect(connect_btn).to_be_visible()
    actor.hover_and_click(connect_btn)

    modal = page.get_by_test_id("x-connect-modal")
    expect(modal).to_be_visible()
    expect(page.get_by_test_id("x-connect-status-header")).to_contain_text(
        "Live X API Not Connected"
    )
    _assert_no_external_loopback_hosts(modal.inner_text())

    # OAuth 2.0 (Browser) is Tab 1 and active by default (Dec 2026+ console.x.com apps)
    tab_oauth2 = page.get_by_test_id("x-tab-oauth2")
    tab_oauth1 = page.get_by_test_id("x-tab-oauth1")
    expect(tab_oauth2).to_have_attribute("aria-selected", "true")
    expect(tab_oauth2).to_contain_text("OAuth 2.0 (Browser)")
    expect(tab_oauth1).to_contain_text("Direct Keys (Legacy 1.0a)")

    expect(page.get_by_test_id("x-panel-oauth2")).to_contain_text("/api/x/oauth/callback")
    presets_group = page.get_by_test_id("x-callback-presets")
    expect(presets_group.locator("button")).to_have_count(2)
    expect(page.get_by_test_id("x-callback-preset-127-0-0-1")).to_be_visible()
    expect(page.get_by_test_id("x-callback-preset-localhost")).to_be_visible()
    for scope in ("tweet.read", "tweet.write", "users.read", "media.write", "offline.access"):
        expect(page.get_by_test_id("x-panel-oauth2")).to_contain_text(scope)
    expect(page.get_by_test_id("x-oauth2-setup-snippet")).to_contain_text(
        "OPENXAGENT_X_OAUTH2_CLIENT_ID"
    )
    actor.hover_and_click(page.get_by_test_id("x-troubleshoot-toggle"))
    expect(page.get_by_test_id("x-troubleshoot-panel")).to_be_visible()
    _assert_no_external_loopback_hosts(modal.inner_text())

    # Switch to Direct Keys (Legacy 1.0a) tab and verify masked inputs
    actor.hover_and_click(tab_oauth1)
    expect(tab_oauth1).to_have_attribute("aria-selected", "true")
    oauth1_panel = page.get_by_test_id("x-panel-oauth1")
    expect(oauth1_panel).to_be_visible()
    expect(oauth1_panel).to_contain_text("x_tokens.sqlite")
    expect(oauth1_panel).to_contain_text("OPENXAGENT_X_*")
    for field_testid in (
        "x-oauth1-api-key",
        "x-oauth1-api-secret",
        "x-oauth1-access-token",
        "x-oauth1-access-token-secret",
    ):
        field = page.get_by_test_id(field_testid)
        expect(field).to_be_visible()
        expect(field).to_have_attribute("type", "password")
    expect(page.get_by_test_id("x-save-oauth1-btn")).to_be_disabled()

    # Run Test Connection -> POST /api/x/verify
    with page.expect_response(
        lambda resp: "/api/x/verify" in resp.url and resp.request.method == "POST"
    ) as verify_resp_info:
        actor.hover_and_click(page.get_by_test_id("x-verify-btn"))
    assert verify_resp_info.value.status == 200
    expect(page.get_by_test_id("x-verify-result")).to_be_visible(timeout=5_000)

    page.keyboard.press("Escape")
    expect(modal).to_be_hidden()


def _verify_manual_x_fallback_and_multi_tweet_receipt(
    page: Any,
    actor: HumanActor,
    expect: Any,
) -> None:
    """Verify Open in X link, Copy Thread confirmation, media download, & multi-tweet URLs."""
    expect(page.get_by_test_id("manual-x-actions")).to_be_visible()
    tweet0_text = page.get_by_test_id("tweet-textarea-0").input_value()
    open_x_btn = page.get_by_test_id("open-x-composer-btn")
    expect(open_x_btn).to_be_visible()
    expect(open_x_btn).to_have_attribute("target", "_blank")
    href = open_x_btn.get_attribute("href") or ""
    assert href.startswith("https://x.com/intent/post?text="), f"Unexpected X intent href: {href}"
    assert quote(tweet0_text[:24], safe="") in href

    # Click Copy Thread -> visual "Copied!" confirmation + success toast
    copy_btn = page.get_by_test_id("copy-thread-btn")
    actor.hover_and_click(copy_btn)
    expect(copy_btn).to_contain_text("Copied!", timeout=4_000)

    # Storyboard preview exposes 1-click Download anchor for manual X posting
    actor.hover_and_click(page.get_by_test_id("tab-storyboard"))
    download_btn = page.get_by_test_id("storyboard-download-asset-btn")
    expect(download_btn).to_be_visible()
    assert download_btn.get_attribute("download") is not None
    assert "/api/media/images/" in (download_btn.get_attribute("href") or "")
    actor.hover_and_click(page.get_by_test_id("tab-composer"))

    # Live publish (Dry-Run OFF -> PublishModal warning -> Confirm) renders multi-tweet links
    actor.hover_and_click(page.get_by_test_id("dry-run-toggle"))
    actor.hover_and_click(page.get_by_test_id("publish-x-btn"))
    expect(page.get_by_test_id("publish-confirm-modal")).to_be_visible()
    expect(page.get_by_test_id("publish-modal-x-warning")).to_be_visible()
    actor.hover_and_click(page.get_by_test_id("confirm-live-publish-btn"))

    receipt = page.get_by_test_id("publish-receipt")
    expect(receipt).to_contain_text("Published live to X", timeout=6_000)
    expect(page.get_by_test_id("receipt-tweet-links")).to_be_visible()
    for idx, expected_label in enumerate(("Open Tweet #1", "#2", "#3")):
        link = page.get_by_test_id(f"receipt-tweet-link-{idx}")
        expect(link).to_be_visible()
        expect(link).to_contain_text(expected_label)
        link_href = link.get_attribute("href") or ""
        assert link_href.startswith("https://x.com/openxagent/status/")


def _exercise_x_oauth_start_options(
    page: Any,
    actor: HumanActor,
    expect: Any,
    *,
    base_url: str,
    localhost_callback: str,
    loopback_ip_callback: str,
) -> str:
    """Exercise strictly local callback presets, media.write scope toggle, & auth host."""
    page.goto(base_url, wait_until="networkidle")
    actor.hover_and_click(page.get_by_test_id("sidebar-x-status-btn"))
    modal = page.get_by_test_id("x-connect-modal")
    expect(modal).to_be_visible()
    expect(page.get_by_test_id("x-proxy-badge")).to_contain_text("Proxy Active")
    expect(page.get_by_test_id("x-tab-oauth2")).to_have_attribute("aria-selected", "true")

    presets = page.get_by_test_id("x-callback-presets")
    expect(presets).to_be_visible()
    expect(presets.locator("button")).to_have_count(2)
    _assert_no_external_loopback_hosts(modal.inner_text())

    actor.hover_and_click(page.get_by_test_id("x-callback-preset-localhost"))
    expect(page.get_by_test_id("x-callback-url-display")).to_have_text(localhost_callback)

    with page.expect_response(
        lambda resp: "/api/x/oauth/start" in resp.url and resp.request.method == "GET"
    ) as start_resp_1:
        actor.hover_and_click(page.get_by_test_id("x-oauth-start-btn"))
    assert start_resp_1.value.status == 200
    qs1 = parse_qs(urlparse(start_resp_1.value.request.url).query)
    assert qs1.get("redirect_uri") == [localhost_callback]
    assert qs1.get("include_media_scope") == ["true"]
    assert qs1.get("auth_host") == ["x.com"]
    page.wait_for_url("https://x.com/**", timeout=5_000)
    nav_qs1 = parse_qs(urlparse(page.url).query)
    assert nav_qs1.get("redirect_uri") == [localhost_callback]
    assert "media.write" in nav_qs1.get("scope", [""])[0]

    page.goto(base_url, wait_until="networkidle")
    actor.hover_and_click(page.get_by_test_id("sidebar-x-status-btn"))
    expect(page.get_by_test_id("x-connect-modal")).to_be_visible()
    actor.hover_and_click(page.get_by_test_id("x-callback-preset-127-0-0-1"))
    expect(page.get_by_test_id("x-callback-url-display")).to_have_text(loopback_ip_callback)

    media_toggle = page.get_by_test_id("x-media-scope-toggle")
    expect(media_toggle).to_be_checked()
    actor.hover_and_click(media_toggle)
    expect(media_toggle).not_to_be_checked()
    page.get_by_test_id("x-auth-host-select").select_option("twitter.com")

    with page.expect_response(
        lambda resp: "/api/x/oauth/start" in resp.url and resp.request.method == "GET"
    ) as start_resp_2:
        actor.hover_and_click(page.get_by_test_id("x-oauth-start-btn"))
    assert start_resp_2.value.status == 200
    qs2 = parse_qs(urlparse(start_resp_2.value.request.url).query)
    assert qs2.get("redirect_uri") == [loopback_ip_callback]
    assert qs2.get("include_media_scope") == ["false"]
    assert qs2.get("auth_host") == ["twitter.com"]
    page.wait_for_url("https://twitter.com/**", timeout=5_000)
    nav_qs2 = parse_qs(urlparse(page.url).query)
    assert nav_qs2.get("redirect_uri") == [loopback_ip_callback]
    assert "media.write" not in nav_qs2.get("scope", [""])[0]
    return str(nav_qs2["state"][0])


def _exercise_x_oauth_manual_complete(
    page: Any,
    actor: HumanActor,
    expect: Any,
    *,
    base_url: str,
    loopback_ip_callback: str,
    oauth_state: str,
) -> None:
    """Expand troubleshooting panel & submit manual callback URL via POST /api/x/oauth/complete."""
    page.goto(base_url, wait_until="networkidle")
    actor.hover_and_click(page.get_by_test_id("sidebar-x-status-btn"))
    modal = page.get_by_test_id("x-connect-modal")
    expect(modal).to_be_visible()
    expect(page.get_by_test_id("x-tab-oauth2")).to_have_attribute("aria-selected", "true")
    actor.hover_and_click(page.get_by_test_id("x-troubleshoot-toggle"))

    troubleshoot_panel = page.get_by_test_id("x-troubleshoot-panel")
    expect(troubleshoot_panel).to_be_visible()
    expect(troubleshoot_panel).to_contain_text(loopback_ip_callback)
    expect(troubleshoot_panel).to_contain_text("Read and write")
    _assert_no_external_loopback_hosts(modal.inner_text())

    manual_url = f"{loopback_ip_callback}?state={oauth_state}&code=mock-e2e-code-77"
    actor.clear_and_type(page.get_by_test_id("x-manual-callback-input"), manual_url, delay_ms=1)
    with page.expect_response(
        lambda resp: "/api/x/oauth/complete" in resp.url and resp.request.method == "POST"
    ) as complete_resp:
        actor.hover_and_click(page.get_by_test_id("x-manual-callback-submit"))
    assert complete_resp.value.status == 200

    expect(page.get_by_test_id("x-connect-status-header")).to_contain_text(
        "@diag_creator · Connected via OAuth 2.0", timeout=5_000
    )
    expect(page.get_by_test_id("toast-success")).to_contain_text("@diag_creator", timeout=5_000)
    expect(page.get_by_test_id("sidebar-x-status-btn")).to_contain_text("@diag_creator")


def _verify_direct_oauth1_keys_connect_and_disconnect(
    tmp_path: Path,
    playwright_browser: Any,
    expect: Any,
) -> None:
    """Verify Direct Keys (OAuth 1.0a) default tab, POST /api/x/credentials, & Disconnect."""
    direct_root = tmp_path / "x_direct_oauth1_e2e"
    direct_root.mkdir(parents=True, exist_ok=True)

    def _x_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/2/users/me":
            return httpx.Response(
                200,
                json={
                    "data": {
                        "id": "99",
                        "username": "direct_creator",
                        "name": "Direct Creator",
                    }
                },
            )
        return httpx.Response(404, json={"detail": "Not found"})

    x_client = httpx.AsyncClient(transport=httpx.MockTransport(_x_handler))
    handle, srv, thread = _start_studio_server(
        direct_root,
        env_status=(True, True, False),
        x_http_client=x_client,
    )
    try:
        ctx = playwright_browser.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        _stub_external_fonts(page)
        actor = HumanActor(page)

        page.goto(handle.base_url, wait_until="networkidle")
        sidebar_x = page.get_by_test_id("sidebar-x-status-btn")
        expect(sidebar_x).to_contain_text("Connect X")
        actor.hover_and_click(sidebar_x)

        modal = page.get_by_test_id("x-connect-modal")
        expect(modal).to_be_visible()
        _assert_no_external_loopback_hosts(modal.inner_text())
        expect(page.get_by_test_id("x-tab-oauth2")).to_have_attribute("aria-selected", "true")
        actor.hover_and_click(page.get_by_test_id("x-tab-oauth1"))
        expect(page.get_by_test_id("x-tab-oauth1")).to_have_attribute("aria-selected", "true")

        # Fill all 4 password-masked OAuth 1.0a fields & click Verify & Connect X Account
        field_inputs = (
            ("x-oauth1-api-key", f"demo-consumer-{uuid4().hex[:8]}"),
            ("x-oauth1-api-secret", f"demo-csec-{uuid4().hex[:8]}"),
            ("x-oauth1-access-token", f"demo-user-{uuid4().hex[:8]}"),
            ("x-oauth1-access-token-secret", f"demo-usec-{uuid4().hex[:8]}"),
        )
        for testid, value in field_inputs:
            actor.clear_and_type(page.get_by_test_id(testid), value, delay_ms=1)

        with page.expect_response(
            lambda resp: "/api/x/credentials" in resp.url and resp.request.method == "POST"
        ) as save_resp:
            actor.hover_and_click(page.get_by_test_id("x-save-oauth1-btn"))
        assert save_resp.value.status == 200

        expect(page.get_by_test_id("x-connect-status-header")).to_contain_text(
            "@direct_creator · Connected via OAuth 1.0a", timeout=5_000
        )
        expect(page.get_by_test_id("toast-success")).to_contain_text(
            "Connected @direct_creator — Live X API ready", timeout=5_000
        )
        expect(sidebar_x).to_contain_text("@direct_creator")

        # Secrets are purged from React form inputs immediately after save
        for testid, _ in field_inputs:
            expect(page.get_by_test_id(testid)).to_have_value("")

        # Disconnect button is shown for stored_in_db OAuth 1.0a credentials & clears cleanly
        disconnect_btn = page.get_by_test_id("x-disconnect-btn")
        expect(disconnect_btn).to_be_visible()
        with page.expect_response(
            lambda resp: "/api/x/disconnect" in resp.url and resp.request.method == "POST"
        ) as disconnect_resp:
            actor.hover_and_click(disconnect_btn)
        assert disconnect_resp.value.status == 200
        expect(page.get_by_test_id("x-connect-status-header")).to_contain_text(
            "Live X API Not Connected", timeout=5_000
        )
        expect(sidebar_x).to_contain_text("Connect X")
        expect(disconnect_btn).to_have_count(0)

        actor.assert_clean_session()
        ctx.close()
    finally:
        srv.should_exit = True
        thread.join(timeout=5.0)
        close_thread = threading.Thread(target=lambda: asyncio.run(x_client.aclose()))
        close_thread.start()
        close_thread.join(timeout=5.0)


def _verify_oauth2_diagnostics_presets_and_manual_complete(
    tmp_path: Path,
    playwright_browser: Any,
    monkeypatch: pytest.MonkeyPatch,
    expect: Any,
) -> None:
    """Verify strictly local callback presets, media scope toggle, & manual OAuth completion."""
    diag_root = tmp_path / "x_oauth_diag_e2e"
    diag_root.mkdir(parents=True, exist_ok=True)
    localhost_callback = "http://localhost:8000/api/x/oauth/callback"
    loopback_ip_callback = "http://127.0.0.1:8000/api/x/oauth/callback"

    def _x_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/2/oauth2/token":
            return httpx.Response(
                200,
                json={
                    "token_type": "bearer",
                    "expires_in": 7200,
                    "access_token": f"e2e-diag-access-{uuid4().hex}",
                    "refresh_token": f"e2e-diag-refresh-{uuid4().hex}",
                    "scope": "tweet.read tweet.write users.read offline.access",
                },
            )
        if request.url.path == "/2/users/me":
            return httpx.Response(
                200,
                json={
                    "data": {
                        "id": "77",
                        "username": "diag_creator",
                        "name": "Diag Creator",
                    }
                },
            )
        return httpx.Response(404, json={"detail": "Not found"})

    with monkeypatch.context() as mp:
        mp.setenv("OPENXAGENT_X_OAUTH2_CLIENT_ID", "e2e-diag-client-id")
        mp.setenv("HTTPS_PROXY", "http://127.0.0.1:7897")
        x_client = httpx.AsyncClient(transport=httpx.MockTransport(_x_handler))
        handle, srv, thread = _start_studio_server(
            diag_root,
            env_status=(True, True, False),
            x_http_client=x_client,
        )
        try:
            ctx = playwright_browser.new_context(viewport={"width": 1440, "height": 900})
            page = ctx.new_page()
            _stub_external_fonts(page)
            page.route(
                "https://x.com/**",
                lambda route: route.fulfill(
                    status=200,
                    content_type="text/html",
                    body="<html><body>Mock X Authorize</body></html>",
                ),
            )
            page.route(
                "https://twitter.com/**",
                lambda route: route.fulfill(
                    status=200,
                    content_type="text/html",
                    body="<html><body>Mock Twitter Authorize</body></html>",
                ),
            )
            actor = HumanActor(page)
            oauth_state = _exercise_x_oauth_start_options(
                page,
                actor,
                expect,
                base_url=handle.base_url,
                localhost_callback=localhost_callback,
                loopback_ip_callback=loopback_ip_callback,
            )
            _exercise_x_oauth_manual_complete(
                page,
                actor,
                expect,
                base_url=handle.base_url,
                loopback_ip_callback=loopback_ip_callback,
                oauth_state=oauth_state,
            )
            actor.assert_clean_session()
            ctx.close()
        finally:
            srv.should_exit = True
            thread.join(timeout=5.0)
            close_thread = threading.Thread(target=lambda: asyncio.run(x_client.aclose()))
            close_thread.start()
            close_thread.join(timeout=5.0)


def _verify_connected_oauth2_verify_and_disconnect(
    tmp_path: Path,
    playwright_browser: Any,
    expect: Any,
) -> None:
    """Verify OAuth 2.0 connected status, live POST /api/x/verify, & POST /api/x/disconnect."""
    x_root = tmp_path / "x_connected_e2e"
    x_root.mkdir(parents=True, exist_ok=True)
    token_store = XTokenStore(x_root / "x_tokens.sqlite")
    demo_access = f"e2e-oauth2-access-{uuid4().hex}"
    demo_refresh = f"e2e-oauth2-refresh-{uuid4().hex}"
    token_store.save(
        XOAuth2TokenRecord(
            access_token=demo_access,
            refresh_token=demo_refresh,
            expires_at=time.time() + 3600.0,
            scope="tweet.read tweet.write users.read media.write offline.access",
            user_id="42",
            username="obsidian_creator",
            name="Obsidian Creator",
        )
    )

    def _x_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/2/users/me":
            return httpx.Response(
                200,
                json={
                    "data": {
                        "id": "42",
                        "username": "obsidian_creator",
                        "name": "Obsidian Creator",
                    }
                },
            )
        return httpx.Response(404, json={"detail": "Not found"})

    x_client = httpx.AsyncClient(transport=httpx.MockTransport(_x_handler))
    handle, srv, thread = _start_studio_server(
        x_root,
        env_status=(True, True, True),
        x_http_client=x_client,
    )
    try:
        ctx = playwright_browser.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        _stub_external_fonts(page)
        actor = HumanActor(page)

        page.goto(f"{handle.base_url}/?x_connected=1", wait_until="networkidle")
        expect(page.get_by_test_id("toast-success")).to_contain_text(
            "@obsidian_creator", timeout=5_000
        )
        assert "x_connected=" not in page.url

        sidebar_x = page.get_by_test_id("sidebar-x-status-btn")
        expect(sidebar_x).to_contain_text("@obsidian_creator")
        actor.hover_and_click(sidebar_x)

        expect(page.get_by_test_id("x-connect-modal")).to_be_visible()
        expect(page.get_by_test_id("x-connect-status-header")).to_contain_text(
            "@obsidian_creator · Connected via OAuth 2.0"
        )

        with page.expect_response(
            lambda resp: "/api/x/verify" in resp.url and resp.request.method == "POST"
        ) as ok_verify_resp:
            actor.hover_and_click(page.get_by_test_id("x-verify-btn"))
        assert ok_verify_resp.value.status == 200
        expect(page.get_by_test_id("x-verify-result")).to_contain_text(
            "@obsidian_creator verified!", timeout=5_000
        )

        # Disconnect OAuth 2.0 account -> reverts cleanly to Live X API Not Connected
        with page.expect_response(
            lambda resp: "/api/x/disconnect" in resp.url and resp.request.method == "POST"
        ) as disconnect_resp:
            actor.hover_and_click(page.get_by_test_id("x-disconnect-btn"))
        assert disconnect_resp.value.status == 200
        expect(page.get_by_test_id("x-connect-status-header")).to_contain_text(
            "Live X API Not Connected", timeout=5_000
        )
        expect(sidebar_x).to_contain_text("Connect X")

        actor.assert_clean_session()
        ctx.close()
    finally:
        srv.should_exit = True
        thread.join(timeout=5.0)
        close_thread = threading.Thread(target=lambda: asyncio.run(x_client.aclose()))
        close_thread.start()
        close_thread.join(timeout=5.0)


def _seed_approved_mixed_media_campaign(root: Path, thread_id: str) -> None:
    """Seed an approved 3-tweet campaign with 2 PNG images and 1 MP4 video."""
    now = utc_now_iso()
    images_dir = root / "drafts" / "images"
    videos_dir = root / "drafts" / "videos"
    images_dir.mkdir(parents=True, exist_ok=True)
    videos_dir.mkdir(parents=True, exist_ok=True)
    (images_dir / f"{thread_id}_img1.png").write_bytes(_make_png_bytes((212, 175, 55)))
    (images_dir / f"{thread_id}_img2.png").write_bytes(_make_png_bytes((52, 211, 153)))
    (videos_dir / f"{thread_id}_vid1.mp4").write_bytes(_make_valid_mp4_bytes())

    posts = [
        "1/ Shipped a dedicated Obsidian & Brushed Gold Publish to X widget in openxagent.",
        "2/ Connected X accounts auto-arm Live Ready mode — zero hunting behind Dry-Run toggles.",
        "3/ One click in TopBar or Companion Rail opens live confirmation with full media summary.",
    ]
    media = [
        MediaAssetItem(
            asset_id=f"{thread_id}_vid1",
            kind="video",
            url=f"/api/media/videos/{thread_id}_vid1.mp4",
            filename=f"{thread_id}_vid1.mp4",
            mime_type="video/mp4",
            width_px=1280,
            height_px=720,
            duration_s=4.0,
            resolution="720p",
            aspect_ratio="16:9",
            fps=24,
            has_audio=True,
            prompt="Obsidian gold hero video",
            provider="openrouter/google/gemini-omni-1.2-flash",
            cost_usd=0.28,
            attached_tweet_index=0,
        ),
        MediaAssetItem(
            asset_id=f"{thread_id}_img1",
            kind="image",
            url=f"/api/media/images/{thread_id}_img1.png",
            filename=f"{thread_id}_img1.png",
            mime_type="image/png",
            width_px=640,
            height_px=360,
            resolution="1K",
            aspect_ratio="16:9",
            output_format="png",
            prompt="Gold graphic 1",
            provider="openrouter/google/gemini-nano-banana-3",
            cost_usd=0.025,
            attached_tweet_index=1,
        ),
        MediaAssetItem(
            asset_id=f"{thread_id}_img2",
            kind="image",
            url=f"/api/media/images/{thread_id}_img2.png",
            filename=f"{thread_id}_img2.png",
            mime_type="image/png",
            width_px=640,
            height_px=360,
            resolution="1K",
            aspect_ratio="16:9",
            output_format="png",
            prompt="Emerald graphic 2",
            provider="openrouter/google/gemini-nano-banana-3",
            cost_usd=0.025,
            attached_tweet_index=2,
        ),
    ]

    async def _seed_row() -> None:
        seeder = CampaignManager(
            campaigns_db_path=root / "campaigns.sqlite",
            checkpoints_db_path=root / "checkpoints.sqlite",
            cost_ledger_db_path=root / "cost_ledger.sqlite",
            drafts_dir=root / "drafts",
            global_budget_cap_usd=5.0,
        )
        await seeder.startup()
        seeded = CampaignDetail(
            thread_id=thread_id,
            demand="Obsidian & Brushed Gold Publish to X widget showcase",
            mode="thread",
            status="approved",
            human_approved=True,
            selected_topic=TopicAlternativeItem(
                index=0,
                title="Obsidian & Gold Publish to X Widget",
                angle="Always-visible live X publishing with deliberate confirmation.",
                virality_score=0.94,
                mood_alignment=0.91,
            ),
            x_thread=XThreadDetail(posts=posts, hashtags=["#BuildInPublic"]),
            draft_markdown="\n\n".join(posts),
            media=media,
            critic=CriticDetail(
                iteration=1,
                overall_score=94.0,
                weighted_average=94.0,
                quality_band="green",
                delta_vs_previous=4.0,
            ),
            safety=SafetyDetail(
                passed=True,
                risk_score=0.02,
                recommended_action="approve",
                flags=[],
            ),
            created_at=now,
            updated_at=now,
            cost=CampaignCostDetail(total_usd=0.33, cap_usd=5.0, call_count=3),
        )
        await seeder._persist_campaign(seeded)
        await seeder.shutdown()

    seed_err: list[BaseException] = []

    def _run_seed() -> None:
        try:
            asyncio.run(_seed_row())
        except BaseException as exc:  # pragma: no cover - surfaced below
            seed_err.append(exc)

    seed_thread = threading.Thread(target=_run_seed)
    seed_thread.start()
    seed_thread.join(timeout=10.0)
    assert not seed_err, f"Failed seeding approved campaign: {seed_err[0]}"


def _verify_connected_publish_widget_flow(
    page: Any,
    actor: HumanActor,
    expect: Any,
    *,
    base_url: str,
    thread_id: str,
) -> None:
    """Verify connected smart-live default, @handle sync, Storyboard CTA, & TopBar publish."""
    page.goto(f"{base_url}/?campaign={thread_id}", wait_until="networkidle")
    expect(page.get_by_test_id("x-thread-composer")).to_be_visible(timeout=8_000)

    # Tweet cards reflect the connected @oauth2_creator handle instead of hardcoded @demo_handle
    expect(page.get_by_test_id("tweet-handle-0")).to_have_text("@oauth2_creator", timeout=6_000)
    expect(page.get_by_test_id("tweet-handle-1")).to_have_text("@oauth2_creator")

    # Smart live default: dry-run-toggle auto-switches OFF -> publish-x-btn says Post Thread to X
    dry_toggle = page.get_by_test_id("dry-run-toggle")
    expect(dry_toggle).to_have_attribute("aria-checked", "false", timeout=6_000)
    expect(page.get_by_test_id("publish-x-widget")).to_be_visible()
    expect(page.get_by_test_id("publish-x-widget-status")).to_have_text("Live Ready")
    expect(page.get_by_test_id("publish-x-btn")).to_contain_text("Post Thread to X")

    # Storyboard displays @oauth2_creator handle and compact Publish Live button when Dry-Run ON
    actor.hover_and_click(page.get_by_test_id("tab-storyboard"))
    expect(page.get_by_test_id("storyboard-x-handle")).to_contain_text("@oauth2_creator")
    expect(page.get_by_test_id("storyboard-publish-btn")).to_contain_text("Post Thread to X")
    actor.hover_and_click(page.get_by_test_id("tab-composer"))

    # TopBar Publish to X pill opens PublishModal directly with rich mixed-media summary
    topbar_btn = page.get_by_test_id("topbar-publish-x-btn")
    expect(topbar_btn).to_be_visible()
    expect(topbar_btn).to_be_enabled()
    expect(topbar_btn).to_contain_text("Publish to X")
    actor.hover_and_click(topbar_btn)

    modal = page.get_by_test_id("publish-confirm-modal")
    expect(modal).to_be_visible()
    expect(page.get_by_test_id("cancel-live-publish-btn")).to_be_focused()
    summary = page.get_by_test_id("publish-modal-media-summary")
    expect(summary).to_contain_text("3 tweets · 2 images · 1 video")
    expect(summary).to_contain_text("@oauth2_creator")
    expect(page.get_by_test_id("publish-modal-mixed-media-note")).to_contain_text(
        "Video attaches to Tweet #1; images distribute cleanly to remaining tweets per X API rules."
    )

    # Confirm live publish -> TopBar transitions cleanly to Emerald Published on X link
    with page.expect_response(
        lambda resp: (
            f"/api/campaigns/{thread_id}/publish" in resp.url and resp.request.method == "POST"
        )
    ) as pub_resp:
        actor.hover_and_click(page.get_by_test_id("confirm-live-publish-btn"))
    assert pub_resp.value.status == 200

    published_link = page.get_by_test_id("topbar-published-link")
    expect(published_link).to_be_visible(timeout=6_000)
    expect(published_link).to_contain_text("Published on X")
    expect(published_link).to_have_attribute("target", "_blank")
    expect(topbar_btn).to_have_count(0)
    expect(page.get_by_test_id("publish-x-widget-status")).to_have_text("Published")
    expect(page.get_by_test_id("publish-receipt")).to_contain_text("Published live to X")


# ---------------------------------------------------------------------------
# 21 Genuine Human-Mimicking Playwright GUI E2E Scenarios
# ---------------------------------------------------------------------------


@pytest.mark.ui
class TestHybridXStudioHumanE2E:
    """21 human-interaction browser scenarios across every Studio feature."""

    def test_01_first_visit_x_only_obsidian_gold_dark_theme_and_starter_chip(
        self,
        human_studio_server: _StudioServerHandle,
        human_page: tuple[Any, HumanActor],
    ) -> None:
        from playwright.sync_api import expect

        page, actor = human_page
        page.goto(human_studio_server.base_url, wait_until="networkidle")

        expect(page.get_by_text("What do you want to post on X?")).to_be_visible()
        body_text = page.locator("body").inner_text()
        for legacy in ("Medium", "WeChat", "Weixin"):
            assert legacy not in body_text

        # Default TopBar pill reflects OpenRouter + Gemini 4 Neon + Max thinking
        pill = page.get_by_test_id("model-settings-pill")
        expect(pill).to_contain_text("OpenRouter")
        expect(pill).to_contain_text("Max")

        # Verify Dark-Only Obsidian & Brushed Gold theme (no Light Mode / theme-toggle button)
        assert "dark" in (page.locator("html").get_attribute("class") or "")
        expect(page.get_by_test_id("theme-toggle")).to_have_count(0)
        body_bg = page.evaluate("() => getComputedStyle(document.body).backgroundColor")
        assert body_bg == "rgb(8, 8, 10)", f"Expected obsidian canvas rgb(8, 8, 10), got {body_bg}"
        cta = page.get_by_test_id("launch-create-btn")
        cta_bg = cta.evaluate("el => getComputedStyle(el).backgroundColor")
        cta_color = cta.evaluate("el => getComputedStyle(el).color")
        assert cta_bg == "rgb(212, 175, 55)", f"Expected brushed gold bg, got {cta_bg}"
        assert cta_color == "rgb(9, 9, 11)", f"Expected high-contrast obsidian ink, got {cta_color}"

        # Stays Dark-Only Obsidian & Gold across full page.reload()
        page.reload(wait_until="networkidle")
        assert "dark" in (page.locator("html").get_attribute("class") or "")
        expect(page.get_by_test_id("theme-toggle")).to_have_count(0)

        # Clicking a starter prompt chip fills demand-input
        actor.hover_and_click(page.get_by_test_id("starter-prompt-0"))
        assert len(page.get_by_test_id("demand-input").input_value().strip()) > 10

    def test_02_dual_provider_dynamic_model_picker_and_max_thinking_level(
        self,
        human_studio_server: _StudioServerHandle,
        human_page: tuple[Any, HumanActor],
    ) -> None:
        from playwright.sync_api import expect

        page, actor = human_page
        page.goto(human_studio_server.base_url, wait_until="networkidle")

        # Open Model Settings Modal via TopBar pill
        actor.hover_and_click(page.get_by_test_id("model-settings-pill"))
        expect(page.get_by_test_id("model-settings-modal")).to_be_visible()

        # Verify Maximum thinking default & OpenRouter effective effort badge
        expect(page.get_by_test_id("thinking-level-max")).to_have_attribute("aria-checked", "true")
        expect(page.get_by_test_id("effective-thinking-badge")).to_contain_text("xhigh")

        # Switch thinking level High -> Max
        actor.hover_and_click(page.get_by_test_id("thinking-level-high"))
        expect(page.get_by_test_id("thinking-level-high")).to_have_attribute("aria-checked", "true")
        actor.hover_and_click(page.get_by_test_id("thinking-level-max"))
        expect(page.get_by_test_id("thinking-level-max")).to_have_attribute("aria-checked", "true")

        # Dynamic searchable OpenRouter reasoning model picker
        actor.hover_and_click(page.get_by_test_id("model-picker-reasoning-trigger"))
        actor.type_into(page.get_by_test_id("model-picker-search"), "hydrogen")
        opt_h = page.get_by_test_id("model-option-google/gemini-4-hydrogen")
        expect(opt_h).to_be_visible()
        actor.hover_and_click(opt_h)
        expect(page.get_by_test_id("model-picker-reasoning-trigger")).to_contain_text("Hydrogen")

        # Trigger live catalog refresh
        before_refreshes = len(human_studio_server.catalog.refresh_calls)
        actor.hover_and_click(page.get_by_test_id("refresh-models-btn"))
        expect(page.get_by_test_id("model-picker-reasoning-trigger")).to_be_visible()
        assert len(human_studio_server.catalog.refresh_calls) > before_refreshes

        # Switch provider to Direct Google Gemini API inside modal (deduplicated single fetch!)
        gemini_catalog_requests: list[str] = []
        page.on(
            "request",
            lambda req: (
                gemini_catalog_requests.append(req.url)
                if "/api/providers/models?provider=gemini&refresh=false" in req.url
                else None
            ),
        )
        actor.hover_and_click(page.get_by_test_id("provider-gemini-btn"))
        expect(page.get_by_test_id("model-picker-reasoning-trigger")).to_contain_text(
            "Gemini 4 Neon", timeout=5_000
        )
        dedup_msg = f"Expected deduplicated Gemini catalog fetch, got {gemini_catalog_requests}"
        assert len(gemini_catalog_requests) == 1, dedup_msg
        actor.hover_and_click(page.get_by_test_id("model-picker-reasoning-trigger"))
        actor.type_into(page.get_by_test_id("model-picker-search"), "carbon")
        actor.hover_and_click(page.get_by_test_id("model-option-gemini-4-carbon"))
        expect(page.get_by_test_id("model-picker-reasoning-trigger")).to_contain_text("Carbon")

        # Reset defaults & close via Escape key
        actor.hover_and_click(page.get_by_test_id("reset-model-defaults-btn"))
        expect(page.get_by_test_id("model-picker-reasoning-trigger")).to_contain_text("Neon")
        page.keyboard.press("Escape")
        expect(page.get_by_test_id("model-settings-modal")).to_be_hidden()

        # Quick provider switch on Zen Launcher back to OpenRouter updates TopBar pill
        actor.hover_and_click(page.get_by_test_id("zen-provider-openrouter"))
        expect(page.get_by_test_id("model-settings-pill")).to_contain_text("OpenRouter")

    def test_03_zen_launcher_controls_shortcut_launch_and_3_angle_citations(
        self,
        human_studio_server: _StudioServerHandle,
        human_page: tuple[Any, HumanActor],
    ) -> None:
        from playwright.sync_api import expect

        page, actor = human_page
        page.goto(human_studio_server.base_url, wait_until="networkidle")

        # Exercise Single/Thread toggle, image count, Omni video toggle, 3-angle toggle, budget cap
        actor.hover_and_click(page.get_by_test_id("mode-single-btn"))
        actor.hover_and_click(page.get_by_test_id("mode-thread-btn"))
        actor.hover_and_click(page.get_by_test_id("image-count-2"))
        actor.hover_and_click(page.get_by_test_id("toggle-video"))
        expect(page.get_by_test_id("toggle-video")).to_contain_text("Omni 1.2")
        actor.hover_and_click(page.get_by_test_id("toggle-3-angles"))
        actor.hover_and_click(page.get_by_test_id("toggle-3-angles"))
        actor.clear_and_type(page.get_by_test_id("budget-cap-input"), "4.50")

        # Type demand and launch via Ctrl/Cmd+Enter keyboard shortcut
        actor.clear_and_type(
            page.get_by_test_id("demand-input"),
            "Why minimal AI studios ship better X threads",
        )
        page.keyboard.press("ControlOrMeta+Enter")

        expect(page.get_by_test_id("angle-cards-grid")).to_be_visible(timeout=10_000)
        expect(page.get_by_test_id("angle-card-0")).to_be_visible()
        expect(page.get_by_test_id("angle-card-1")).to_be_visible()
        expect(page.get_by_test_id("angle-card-2")).to_be_visible()

        # Expand citation rationale on Angle #1 and inspect source
        rationale0 = page.get_by_test_id("angle-rationale-0")
        actor.hover_and_click(rationale0.locator("summary"))
        expect(rationale0).to_contain_text("X Creator Canvas Study")

        # Select Angle #2 -> transitions cleanly to X Thread Composer
        actor.hover_and_click(page.get_by_test_id("select-angle-btn-1"))
        expect(page.get_by_test_id("x-thread-composer")).to_be_visible(timeout=10_000)

    def test_04_custom_angle_override_flow(
        self,
        human_studio_server: _StudioServerHandle,
        human_page: tuple[Any, HumanActor],
    ) -> None:
        from playwright.sync_api import expect

        page, actor = human_page
        page.goto(human_studio_server.base_url, wait_until="networkidle")

        actor.type_into(page.get_by_test_id("demand-input"), "Custom angle flow test")
        actor.hover_and_click(page.get_by_test_id("launch-create-btn"))
        expect(page.get_by_test_id("angle-cards-grid")).to_be_visible(timeout=10_000)

        # Open custom angle form, test cancel, re-open and submit custom title + hook
        actor.hover_and_click(page.get_by_test_id("custom-angle-toggle"))
        actor.type_into(page.get_by_test_id("custom-angle-title"), "Draft Cancel Title")
        actor.hover_and_click(page.get_by_test_id("custom-angle-cancel"))
        expect(page.get_by_test_id("custom-angle-title")).to_be_hidden()

        actor.hover_and_click(page.get_by_test_id("custom-angle-toggle"))
        actor.clear_and_type(page.get_by_test_id("custom-angle-title"), "My Bespoke X Angle")
        actor.clear_and_type(
            page.get_by_test_id("custom-angle-hook"),
            "Quiet human-in-the-loop tooling beats noisy AI.",
        )
        actor.hover_and_click(page.get_by_test_id("custom-angle-submit"))

        expect(page.get_by_test_id("x-thread-composer")).to_be_visible(timeout=10_000)
        expect(page.get_by_test_id("tweet-textarea-0")).to_contain_text(
            "My Bespoke X Angle", timeout=5_000
        )

    def test_05_live_ws_progress_pipeline_diff_and_budget_ledger_drawers(
        self,
        human_studio_server: _StudioServerHandle,
        human_page: tuple[Any, HumanActor],
    ) -> None:
        from playwright.sync_api import expect

        page, actor = human_page
        page.goto(human_studio_server.base_url, wait_until="networkidle")

        # Turn off 3-angle pause & trigger WS_SLOW so we observe live streaming status -> Composer
        actor.hover_and_click(page.get_by_test_id("toggle-3-angles"))
        actor.type_into(page.get_by_test_id("demand-input"), "WS_SLOW live stream progress test")
        actor.hover_and_click(page.get_by_test_id("launch-create-btn"))

        # Running status indicator appears while pipeline streams, then lands on Composer
        expect(page.get_by_test_id("x-thread-composer")).to_be_visible(timeout=12_000)
        expect(page.get_by_test_id("quality-score-value")).to_have_text("92", timeout=10_000)

        # Open Pipeline Inspector drawer -> inspect Steps -> switch to Version Diff (v1 <-> v2)
        actor.hover_and_click(page.get_by_test_id("pipeline-pill"))
        expect(page.get_by_test_id("pipeline-drawer")).to_be_visible()
        expect(page.get_by_test_id("pipeline-drawer")).to_contain_text("X Thread Draft")

        actor.hover_and_click(page.get_by_test_id("pipeline-tab-diff"))
        diff_box = page.get_by_test_id("version-diff-output")
        expect(diff_box).to_be_visible()
        assert diff_box.locator("ins").count() >= 1
        assert diff_box.locator("del").count() >= 1

        # Close Pipeline drawer with Escape
        page.keyboard.press("Escape")
        expect(page.get_by_test_id("pipeline-drawer")).to_be_hidden()

        # Open Budget Ledger drawer & verify itemized spend + close via button
        actor.hover_and_click(page.get_by_test_id("budget-pill"))
        budget_drawer = page.get_by_test_id("budget-drawer")
        expect(budget_drawer).to_be_visible()
        expect(budget_drawer).to_contain_text("Global OpenRouter Spend")
        actor.hover_and_click(page.get_by_test_id("drawer-close-btn"))
        expect(budget_drawer).to_be_hidden()

    def test_06_inline_x_thread_char_rings_reorder_delete_and_reload_persistence(
        self,
        human_studio_server: _StudioServerHandle,
        human_page: tuple[Any, HumanActor],
    ) -> None:
        from playwright.sync_api import expect

        page, actor = human_page
        _launch_to_composer(
            page, actor, expect, human_studio_server.base_url, "Inline editing persistence check"
        )

        tweet0 = page.get_by_test_id("tweet-textarea-0")
        ring0_progress = page.locator('[data-testid="char-ring-0"] svg circle').nth(1)

        # Normal (<250 chars) -> Champagne Gold #E8C96D
        actor.clear_and_type(tweet0, "Short crisp hook under 250 characters.")
        expect(ring0_progress).to_have_attribute("stroke", "#E8C96D")

        # Warning band (250..280 chars) -> Amber #F59E0B
        amber_text = ("A" * 245) + " amber zone!"
        actor.clear_and_type(tweet0, amber_text, delay_ms=1)
        expect(ring0_progress).to_have_attribute("stroke", "#F59E0B")

        # Over limit (>280 chars) -> Crimson #FB7185 & publish button disabled
        actor.type_into(tweet0, " " + ("X" * 35), delay_ms=1)
        expect(ring0_progress).to_have_attribute("stroke", "#FB7185")
        expect(page.get_by_test_id("publish-x-btn")).to_be_disabled()

        # Trim back to clean persisted message
        persisted_msg = "Human edited tweet #1 — survives full page reload!"
        actor.clear_and_type(tweet0, persisted_msg, delay_ms=2)
        expect(ring0_progress).to_have_attribute("stroke", "#E8C96D")
        expect(page.get_by_test_id("save-status")).to_contain_text("Saved", timeout=6_000)

        # Add tweet #4, type into it, reorder up -> down -> delete
        actor.hover_and_click(page.get_by_test_id("add-tweet-btn"))
        tweet3 = page.get_by_test_id("tweet-textarea-3")
        expect(tweet3).to_be_visible()
        actor.type_into(tweet3, "Appended tweet #4")

        actor.hover_and_click(page.get_by_test_id("tweet-move-up-3"))
        expect(page.get_by_test_id("tweet-textarea-2")).to_have_value("Appended tweet #4")

        actor.hover_and_click(page.get_by_test_id("tweet-move-down-2"))
        expect(page.get_by_test_id("tweet-textarea-3")).to_have_value("Appended tweet #4")

        actor.hover_and_click(page.get_by_test_id("tweet-remove-3"))
        expect(page.get_by_test_id("tweet-textarea-3")).to_have_count(0)
        expect(page.get_by_test_id("save-status")).to_contain_text("Saved", timeout=6_000)

        # Verify URL query sync + full page.reload() restores edited thread from SQLite
        assert "?campaign=" in page.url
        page.reload(wait_until="networkidle")
        expect(page.get_by_test_id("x-thread-composer")).to_be_visible(timeout=10_000)
        expect(page.get_by_test_id("tweet-textarea-0")).to_have_value(persisted_msg)

    def test_07_ai_polish_pills_and_single_tweet_custom_instruction(
        self,
        human_studio_server: _StudioServerHandle,
        human_page: tuple[Any, HumanActor],
    ) -> None:
        from playwright.sync_api import expect

        page, actor = human_page
        _launch_to_composer(
            page, actor, expect, human_studio_server.base_url, "AI polish workflow test"
        )

        # Click full-thread one-click polish pill ("Sharpen hook")
        actor.hover_and_click(page.get_by_test_id("polish-pill-sharpen-hook"))
        expect(page.get_by_test_id("tweet-textarea-0")).to_contain_text(
            "HookPolished[Sharpen hook]:", timeout=6_000
        )
        tweet0_after_full = page.get_by_test_id("tweet-textarea-0").input_value()

        # Target Tweet #2 specifically via inline card button
        actor.hover_and_click(page.get_by_test_id("tweet-polish-btn-1"))
        expect(page.get_by_test_id("polish-target-pill")).to_contain_text("Tweet #2")

        actor.type_into(
            page.get_by_test_id("polish-instruction-input"),
            "Add benchmark numbers",
        )
        actor.hover_and_click(page.get_by_test_id("polish-submit-btn"))

        expect(page.get_by_test_id("tweet-textarea-1")).to_contain_text(
            "Targeted[Add benchmark numbers]:", timeout=6_000
        )
        # Tweet #1 must remain unchanged by targeted tweet #2 polish
        expect(page.get_by_test_id("tweet-textarea-0")).to_have_value(tweet0_after_full)

    def test_08_hybrid_storyboard_image_regen_omni_video_and_http_206_range(
        self,
        human_studio_server: _StudioServerHandle,
        human_page: tuple[Any, HumanActor],
    ) -> None:
        from playwright.sync_api import expect

        page, actor = human_page
        _launch_to_composer(
            page, actor, expect, human_studio_server.base_url, "Storyboard visual and video test"
        )

        # Click inline media expand button -> opens Concept B Storyboard directly
        actor.hover_and_click(page.get_by_test_id("inline-media-expand-0"))
        expect(page.get_by_test_id("storyboard-canvas")).to_be_visible()

        # Tune aspect ratio, style preset, tweet attachment, prompt, and regenerate image
        actor.hover_and_click(page.get_by_test_id("aspect-ratio-1:1"))
        actor.hover_and_click(page.get_by_test_id("style-preset-cinematic"))
        page.get_by_test_id("attach-tweet-select").select_option("1")
        actor.clear_and_type(
            page.get_by_test_id("storyboard-prompt-input"),
            "Cinematic square visual with obsidian lighting",
        )
        actor.hover_and_click(page.get_by_test_id("storyboard-regenerate-btn"))
        expect(page.get_by_text("Nano Banana 3 image ready")).to_be_visible(timeout=6_000)

        hero_img = page.locator('[data-testid="storyboard-canvas"] img').first
        expect(hero_img).to_be_visible()
        assert hero_img.evaluate("el => el.naturalWidth") > 0

        # Add Google Omni 1.2 Flash video, switch resolution & duration, verify price estimate
        actor.hover_and_click(page.get_by_test_id("storyboard-add-video-btn"))
        expect(page.get_by_test_id("omni-video-controls")).to_be_visible()
        expect(page.get_by_test_id("omni-audio-badge")).to_be_visible()

        actor.hover_and_click(page.get_by_test_id("video-resolution-1080p"))
        page.get_by_test_id("video-duration-select").select_option("6")
        expect(page.get_by_test_id("storyboard-model-estimate")).to_contain_text("$0.63")

        actor.clear_and_type(
            page.get_by_test_id("storyboard-prompt-input"),
            "6-second 1080p Omni motion clip with native studio sound",
        )
        actor.hover_and_click(page.get_by_test_id("storyboard-regenerate-btn"))
        expect(page.get_by_text("Google Omni 1.2 Flash video ready")).to_be_visible(timeout=6_000)

        # Verify <video> rendered & backend supports HTTP 206 Partial Content byte-range streaming
        video_el = page.locator('[data-testid="storyboard-canvas"] video').first
        expect(video_el).to_be_visible()
        video_src = video_el.get_attribute("src")
        assert video_src is not None and "/api/media/videos/" in video_src
        range_resp = page.request.get(
            f"{human_studio_server.base_url}{video_src}",
            headers={"Range": "bytes=0-63"},
        )
        assert range_resp.status == 206
        assert range_resp.headers.get("content-range", "").startswith("bytes 0-63/")

        # Edit paired tweet inside Storyboard & confirm sync when switching back to Composer
        sb_tweet0 = page.get_by_test_id("storyboard-tweet-textarea-0")
        actor.clear_and_type(sb_tweet0, "Synced edit from Storyboard canvas!")
        actor.hover_and_click(page.get_by_test_id("tab-composer"))
        expect(page.get_by_test_id("tweet-textarea-0")).to_have_value(
            "Synced edit from Storyboard canvas!"
        )

    def test_09_rubric_dry_run_live_publish_modal_and_safety_blocked_guard(
        self,
        human_studio_server: _StudioServerHandle,
        human_page: tuple[Any, HumanActor],
    ) -> None:
        from playwright.sync_api import expect

        page, actor = human_page
        _launch_to_composer(
            page, actor, expect, human_studio_server.base_url, "Publish safety and modal test"
        )

        # Expand Quality Score breakdown & verify rubric dimensions
        expect(page.get_by_test_id("safety-badge")).to_contain_text("Safe to post")
        actor.hover_and_click(page.get_by_test_id("rubric-toggle-btn"))
        rubric = page.get_by_test_id("rubric-breakdown")
        expect(rubric).to_be_visible()
        expect(rubric).to_contain_text("Engagement Potential")
        expect(rubric).to_contain_text("Clarity Readability")

        # 1. Dry-Run check (default ON)
        actor.hover_and_click(page.get_by_test_id("publish-x-btn"))
        expect(page.get_by_test_id("publish-receipt")).to_contain_text(
            "Dry-Run verified", timeout=6_000
        )

        # 2. Switch to Live mode -> modal opens with Cancel auto-focused -> Escape cancels
        actor.hover_and_click(page.get_by_test_id("dry-run-toggle"))
        actor.hover_and_click(page.get_by_test_id("publish-x-btn"))
        expect(page.get_by_test_id("publish-confirm-modal")).to_be_visible()
        expect(page.get_by_test_id("cancel-live-publish-btn")).to_be_focused()
        page.keyboard.press("Escape")
        expect(page.get_by_test_id("publish-confirm-modal")).to_be_hidden()
        expect(page.get_by_test_id("publish-receipt")).to_contain_text("Dry-Run verified")

        # 3. Re-open & Confirm live publish
        actor.hover_and_click(page.get_by_test_id("publish-x-btn"))
        actor.hover_and_click(page.get_by_test_id("confirm-live-publish-btn"))
        expect(page.get_by_test_id("publish-receipt")).to_contain_text(
            "Published live to X", timeout=6_000
        )

        # 4. Safety-blocked campaign disables publishing completely
        actor.hover_and_click(page.get_by_test_id("new-x-post-btn"))
        actor.clear_and_type(page.get_by_test_id("demand-input"), "SAFETY_BLOCK campaign test")
        actor.hover_and_click(page.get_by_test_id("launch-create-btn"))
        expect(page.get_by_test_id("angle-cards-grid")).to_be_visible(timeout=10_000)
        actor.hover_and_click(page.get_by_test_id("select-angle-btn-0"))
        expect(page.get_by_test_id("x-thread-composer")).to_be_visible(timeout=10_000)
        expect(page.get_by_test_id("safety-badge")).to_contain_text("Blocked by safety")
        expect(page.get_by_test_id("publish-x-btn")).to_be_disabled()

    def test_10_sidebar_campaign_switching_and_two_step_delete_confirm(
        self,
        human_studio_server: _StudioServerHandle,
        human_page: tuple[Any, HumanActor],
    ) -> None:
        from playwright.sync_api import expect

        page, actor = human_page
        # Create two distinct campaigns so we can switch & delete safely
        _launch_to_composer(
            page, actor, expect, human_studio_server.base_url, "Sidebar Alpha Campaign"
        )
        tid_a = page.url.split("campaign=")[-1]

        actor.hover_and_click(page.get_by_test_id("new-x-post-btn"))
        actor.clear_and_type(page.get_by_test_id("demand-input"), "Sidebar Beta Campaign")
        actor.hover_and_click(page.get_by_test_id("launch-create-btn"))
        expect(page.get_by_test_id("angle-cards-grid")).to_be_visible(timeout=10_000)
        actor.hover_and_click(page.get_by_test_id("select-angle-btn-0"))
        expect(page.get_by_test_id("x-thread-composer")).to_be_visible(timeout=10_000)
        tid_b = page.url.split("campaign=")[-1]
        assert tid_a != tid_b

        # Click Sidebar campaign A -> switches URL and active view
        actor.hover_and_click(page.get_by_test_id(f"sidebar-campaign-{tid_a}"))
        expect(page).to_have_url(f"{human_studio_server.base_url}/?campaign={tid_a}")

        # Two-step delete on campaign B: hover -> first click shows "Delete?" -> blur cancels
        row_b = page.get_by_test_id(f"sidebar-campaign-{tid_b}")
        del_b = page.get_by_test_id(f"delete-campaign-{tid_b}")
        row_b.hover()
        del_b.click()
        expect(del_b).to_have_text("Delete?")
        # Blur resets confirmation without deleting
        actor.hover_and_click(page.get_by_test_id("tweet-textarea-0"))
        expect(row_b).to_be_visible()

        # Hover -> click twice -> campaign B deleted from sidebar
        row_b.hover()
        del_b.click()
        expect(del_b).to_have_text("Delete?")
        del_b.click()
        expect(row_b).to_have_count(0, timeout=5_000)

    def test_11_budget_cap_alert_and_missing_key_banner(
        self,
        human_studio_server: _StudioServerHandle,
        human_page: tuple[Any, HumanActor],
        tmp_path: Path,
        playwright_browser: Any,
    ) -> None:
        from playwright.sync_api import expect

        page, actor = human_page
        page.goto(human_studio_server.base_url, wait_until="networkidle")
        actor.type_into(page.get_by_test_id("demand-input"), "BUDGET_CAP exhausted run")
        actor.hover_and_click(page.get_by_test_id("launch-create-btn"))

        # Campaign transitions cleanly to capped with role="alert" banner (zero 500s!)
        alert = page.get_by_role("alert")
        expect(alert).to_be_visible(timeout=10_000)
        expect(alert).to_contain_text("$5.00")

        # Dedicated offline server with missing provider keys renders missing-key-banner
        nokey_handle, srv, thread = _start_studio_server(
            tmp_path / "nokey", env_status=(False, False, False)
        )
        try:
            ctx = playwright_browser.new_context(viewport={"width": 1440, "height": 900})
            nokey_page = ctx.new_page()
            _stub_external_fonts(nokey_page)
            nokey_actor = HumanActor(nokey_page)
            nokey_page.goto(nokey_handle.base_url, wait_until="networkidle")
            expect(nokey_page.get_by_test_id("missing-key-banner")).to_be_visible()
            nokey_actor.assert_clean_session()
            ctx.close()
        finally:
            srv.should_exit = True
            thread.join(timeout=5.0)

    def test_12_responsive_mobile_viewport_and_keyboard_accessibility(
        self,
        human_studio_server: _StudioServerHandle,
        human_page: tuple[Any, HumanActor],
    ) -> None:
        from playwright.sync_api import expect

        page, actor = human_page
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(human_studio_server.base_url, wait_until="networkidle")

        expect(page.get_by_test_id("demand-input")).to_be_visible()
        # Toggle sidebar closed -> re-opened cleanly via TopBar button
        expect(page.get_by_test_id("new-x-post-btn")).to_be_visible()
        actor.hover_and_click(page.get_by_test_id("toggle-sidebar-btn"))
        expect(page.get_by_test_id("new-x-post-btn")).to_be_hidden()
        actor.hover_and_click(page.get_by_test_id("toggle-sidebar-btn"))
        expect(page.get_by_test_id("new-x-post-btn")).to_be_visible()
        actor.hover_and_click(page.get_by_test_id("toggle-sidebar-btn"))
        expect(page.get_by_test_id("new-x-post-btn")).to_be_hidden()

        # Verify zero unwanted horizontal overflow at 390px mobile width
        overflow_px = page.evaluate(
            "() => document.documentElement.scrollWidth - window.innerWidth"
        )
        overflow_msg = f"Unexpected horizontal overflow on 390px viewport: {overflow_px}px"
        assert overflow_px <= 2, overflow_msg

        # Keyboard Tab traversal across primary Zen Launcher controls without focus trap
        page.get_by_test_id("demand-input").focus()
        expect(page.get_by_test_id("demand-input")).to_be_focused()
        for _ in range(5):
            page.keyboard.press("Tab")
        active_tag = page.evaluate("() => document.activeElement?.tagName || ''")
        assert active_tag in {"BUTTON", "INPUT", "TEXTAREA", "A", "SELECT"}

    def test_13_live_streaming_thinking_activity_feed_degraded_search_and_zero_ws_polling(
        self,
        human_studio_server: _StudioServerHandle,
        human_page: tuple[Any, HumanActor],
    ) -> None:
        """Verify live WS thinking/activity stream, timer, degraded X pill, and 0 polling."""
        from playwright.sync_api import expect

        page, actor = human_page
        page.goto(human_studio_server.base_url, wait_until="networkidle")

        # Track GET /api/campaigns/<id> calls during the live WS streaming window
        streaming_campaign_gets: list[str] = []
        tracking_active = True

        def _on_request(req: Any) -> None:
            if not tracking_active or req.method != "GET":
                return
            url = str(req.url)
            if "/api/campaigns/camp_" in url and "/stream" not in url:
                streaming_campaign_gets.append(url)

        page.on("request", _on_request)

        # Turn off 3-angle pause & launch LIVE_STREAM_THINK run
        actor.hover_and_click(page.get_by_test_id("toggle-3-angles"))
        actor.type_into(
            page.get_by_test_id("demand-input"),
            "LIVE_STREAM_THINK obsidian gold real-time console check",
        )
        actor.hover_and_click(page.get_by_test_id("launch-create-btn"))

        # Live Studio Console appears immediately with real streamed thinking & activity events
        expect(page.get_by_test_id("live-studio-console")).to_be_visible(timeout=8_000)
        thinking_box = page.get_by_test_id("live-thinking-stream")
        expect(thinking_box).to_contain_text("Evaluating creator workflow friction", timeout=8_000)

        # Live Activity Feed displays tool_call, degraded tool_result, and amber 401 notice
        activity_feed = page.get_by_test_id("live-activity-feed")
        expect(activity_feed).to_contain_text("Searching X: obsidian gold ai studio", timeout=8_000)
        expect(page.get_by_test_id("x-search-degraded-pill")).to_contain_text(
            "X live search offline (401)", timeout=8_000
        )

        # 1s ticking elapsed timer advances past 00:00 while streaming
        timer_el = page.get_by_test_id("live-elapsed-timer")
        expect(timer_el).to_be_visible()
        expect(timer_el).not_to_have_text("00:00", timeout=5_000)

        # Thinking stream collapse/expand toggle works smoothly
        actor.hover_and_click(page.get_by_test_id("thinking-toggle-btn"))
        expect(page.get_by_test_id("thinking-toggle-btn")).to_have_attribute(
            "aria-expanded", "false"
        )
        actor.hover_and_click(page.get_by_test_id("thinking-toggle-btn"))
        expect(page.get_by_test_id("thinking-toggle-btn")).to_have_attribute(
            "aria-expanded", "true"
        )

        # Wait for final thinking chunk while still inside scout node (total ~2.6s open WS!)
        expect(thinking_box).to_contain_text("Obsidian & Gold visual pacing", timeout=8_000)
        expect(activity_feed).to_contain_text("$0.0042", timeout=8_000)

        # Stop polling check right before scout node_end transitions to writer/composer
        tracking_active = False
        # Only 1 initial GET /api/campaigns/{id} on create is allowed (ZERO 2s polling storm!)
        assert len(streaming_campaign_gets) <= 1, (
            f"Redundant HTTP polling detected while WebSocket was open: "
            f"{len(streaming_campaign_gets)} GETs ({streaming_campaign_gets})"
        )

        # Run finishes cleanly into Composer -> persisted log survives in Pipeline Inspector Drawer
        expect(page.get_by_test_id("x-thread-composer")).to_be_visible(timeout=12_000)
        actor.hover_and_click(page.get_by_test_id("pipeline-pill"))
        drawer = page.get_by_test_id("pipeline-drawer")
        expect(drawer).to_be_visible()
        expect(drawer.get_by_test_id("drawer-activity-log")).to_contain_text(
            "Searching X: obsidian gold ai studio"
        )
        page.keyboard.press("Escape")
        expect(drawer).to_be_hidden()

    def test_14_universal_resume_from_interrupted_checkpoint_streams_to_review(
        self,
        tmp_path: Path,
        playwright_browser: Any,
    ) -> None:
        """Interrupted campaign (after researcher) shows Sidebar badge + ResumeBanner -> review."""
        from playwright.sync_api import expect

        resume_root = tmp_path / "resume_e2e"
        interrupted_tid = "camp_interrupted01"
        _seed_interrupted_campaign(resume_root, interrupted_tid)

        handle, srv, thread = _start_studio_server(
            resume_root,
            env_status=(True, True, False),
            resume_next_by_thread={interrupted_tid: "writer"},
        )
        try:
            ctx = playwright_browser.new_context(viewport={"width": 1440, "height": 900})
            page = ctx.new_page()
            _stub_external_fonts(page)
            actor = HumanActor(page)

            page.goto(handle.base_url, wait_until="networkidle")

            # Sidebar shows interrupted campaign with warm 'Interrupted · resumable' subtitle
            row = page.get_by_test_id(f"sidebar-campaign-{interrupted_tid}")
            expect(row).to_be_visible(timeout=8_000)
            expect(row).to_contain_text("Interrupted · resumable")

            # Click interrupted campaign -> Resume from Checkpoint card appears in workspace
            actor.hover_and_click(row)
            banner = page.get_by_test_id("resume-banner")
            expect(banner).to_be_visible(timeout=8_000)
            expect(banner).to_contain_text("researcher")
            expect(banner).to_contain_text("$0.0185")
            expect(banner).to_contain_text("server restart")

            # Click primary brushed-gold Resume from Checkpoint button
            actor.hover_and_click(page.get_by_test_id("resume-campaign-btn"))

            # Streams live writer thinking & activity events -> finishes in X Thread Composer!
            expect(page.get_by_test_id("live-studio-console")).to_be_visible(timeout=8_000)
            expect(page.get_by_test_id("live-thinking-stream")).to_contain_text(
                "Loaded persisted research brief", timeout=8_000
            )
            expect(page.get_by_test_id("live-activity-feed")).to_contain_text(
                "Drafting resumed X thread from saved researcher checkpoint", timeout=8_000
            )

            expect(page.get_by_test_id("x-thread-composer")).to_be_visible(timeout=12_000)
            expect(page.get_by_test_id("tweet-textarea-0")).to_contain_text(
                "Resumed seamlessly from the researcher checkpoint"
            )
            expect(page.get_by_test_id("quality-score-value")).to_have_text("92")

            # Verify scout & researcher were NOT re-run during checkpoint resume!
            ran_nodes = handle.executed_nodes.get(interrupted_tid, [])
            assert "writer" in ran_nodes
            assert "scout" not in ran_nodes
            assert "researcher" not in ran_nodes

            actor.assert_clean_session()
            ctx.close()
        finally:
            srv.should_exit = True
            thread.join(timeout=5.0)

    def test_15_human_media_parameters_launcher_and_storyboard(
        self,
        human_studio_server: _StudioServerHandle,
        human_page: tuple[Any, HumanActor],
    ) -> None:
        """Configure custom image/video parameters in Launcher & tweak in Storyboard."""
        from playwright.sync_api import expect

        page, actor = human_page
        page.goto(human_studio_server.base_url, wait_until="networkidle")

        expect(page.get_by_test_id("grok-x-search-badge")).to_be_visible()
        expect(page.get_by_test_id("grok-x-search-badge")).to_contain_text("Grok 4.7 Live X")

        _configure_launcher_media_params(page, actor, expect)

        actor.hover_and_click(page.get_by_test_id("toggle-3-angles"))
        actor.clear_and_type(
            page.get_by_test_id("demand-input"),
            "Granular image and video studio parameter E2E verification",
        )
        actor.hover_and_click(page.get_by_test_id("launch-create-btn"))
        expect(page.get_by_test_id("x-thread-composer")).to_be_visible(timeout=12_000)

        thread_id = page.url.split("campaign=")[-1]
        detail_resp = page.request.get(f"{human_studio_server.base_url}/api/campaigns/{thread_id}")
        assert detail_resp.status == 200
        cfg = detail_resp.json()["config"]
        expected_cfg = {
            "image_resolution": "2K",
            "image_aspect_ratio": "4:5",
            "image_output_format": "webp",
            "image_background": "transparent",
            "image_style_preset": "cinematic",
            "image_negative_prompt": "blurry text watermark",
            "generate_video": True,
            "video_resolution": "1080p",
            "video_aspect_ratio": "9:16",
            "video_duration_s": 8,
            "video_generate_audio": True,
            "video_audio_prompt": "Synth pulse",
            "video_fps": 30,
            "video_camera_motion": "dolly_in",
        }
        for key, expected_val in expected_cfg.items():
            assert cfg[key] == expected_val, f"Mismatch for {key}: {cfg[key]!r} != {expected_val!r}"

        _assert_storyboard_media_param_regen(
            page, actor, expect, human_studio_server.regen_requests
        )

    def test_16_human_global_cap_resume_and_budget_drawer(
        self,
        tmp_path: Path,
        playwright_browser: Any,
    ) -> None:
        """Globally capped campaign auto-opens Global Cap input, resumes 200 OK, & Budget Drawer."""
        from playwright.sync_api import expect

        cap_root = tmp_path / "global_cap_e2e"
        capped_tid = "camp_globalcap01"
        _seed_global_capped_campaign(cap_root, capped_tid)

        handle, srv, thread = _start_studio_server(
            cap_root,
            env_status=(True, True, False),
            resume_next_by_thread={capped_tid: "writer"},
        )
        try:
            ctx = playwright_browser.new_context(viewport={"width": 1440, "height": 900})
            page = ctx.new_page()
            _stub_external_fonts(page)
            actor = HumanActor(page)

            page.goto(handle.base_url, wait_until="networkidle")

            # Click capped campaign -> ResumeBanner auto-opens Global Cap input with both spends
            row = page.get_by_test_id(f"sidebar-campaign-{capped_tid}")
            expect(row).to_be_visible(timeout=8_000)
            actor.hover_and_click(row)

            banner = page.get_by_test_id("resume-banner")
            expect(banner).to_be_visible(timeout=8_000)
            expect(page.get_by_test_id("resume-cap-breakdown")).to_contain_text(
                "Global: $5.26 / $5.00"
            )

            global_cap_input = page.get_by_test_id("resume-global-cap-input")
            expect(global_cap_input).to_be_visible()
            prefilled_val = float(global_cap_input.input_value())
            assert prefilled_val > 5.26

            # Raise Global Cap to $15.00 and click Resume -> 200 OK (no 402!) -> completes live
            actor.clear_and_type(global_cap_input, "15.00")
            with page.expect_response(
                lambda resp: (
                    f"/api/campaigns/{capped_tid}/resume" in resp.url
                    and resp.request.method == "POST"
                )
            ) as resume_resp_info:
                actor.hover_and_click(page.get_by_test_id("resume-campaign-btn"))

            assert resume_resp_info.value.status == 200

            expect(page.get_by_test_id("x-thread-composer")).to_be_visible(timeout=12_000)
            expect(page.get_by_test_id("tweet-textarea-0")).to_contain_text(
                "Resumed seamlessly from the researcher checkpoint"
            )
            expect(page.get_by_test_id("budget-pill")).to_contain_text("$15.00", timeout=6_000)

            # Open Budget Drawer and raise Global Cap via PATCH /api/budget/cap to $25.00
            actor.hover_and_click(page.get_by_test_id("budget-pill"))
            expect(page.get_by_test_id("budget-drawer")).to_be_visible()
            drawer_cap_input = page.get_by_test_id("budget-global-cap-input")
            expect(drawer_cap_input).to_have_value("15.00")

            actor.clear_and_type(drawer_cap_input, "25.00")
            with page.expect_response(
                lambda resp: "/api/budget/cap" in resp.url and resp.request.method == "PATCH"
            ) as patch_resp_info:
                actor.hover_and_click(page.get_by_test_id("budget-global-cap-save"))

            assert patch_resp_info.value.status == 200
            expect(page.get_by_test_id("budget-pill")).to_contain_text("$25.00", timeout=6_000)

            # Persists across full page reload
            page.reload(wait_until="networkidle")
            expect(page.get_by_test_id("budget-pill")).to_contain_text("$25.00", timeout=6_000)

            actor.assert_clean_session()
            ctx.close()
        finally:
            srv.should_exit = True
            thread.join(timeout=5.0)

    def test_17_human_review_approval_widget_and_capped_approve(
        self,
        human_studio_server: _StudioServerHandle,
        human_page: tuple[Any, HumanActor],
        tmp_path: Path,
        playwright_browser: Any,
    ) -> None:
        """Verify Human Review & Approval widget on awaiting_review & capped safety=None drafts."""
        from playwright.sync_api import expect

        page, actor = human_page
        _verify_awaiting_review_approval_flow(page, actor, expect, human_studio_server.base_url)

        cap_draft_root = tmp_path / "capped_draft_approve_e2e"
        capped_tid = "camp_cappeddraft01"
        _seed_capped_draft_campaign(cap_draft_root, capped_tid)

        safety_calls: list[str] = []

        async def _offline_safety_eval(campaign: CampaignDetail) -> SafetyDetail:
            safety_calls.append(campaign.thread_id)
            return SafetyDetail(
                passed=True,
                risk_score=0.04,
                recommended_action="approve",
                flags=[],
            )

        handle, srv, thread = _start_studio_server(
            cap_draft_root,
            env_status=(True, True, False),
            safety_evaluator=_offline_safety_eval,
        )
        try:
            ctx = playwright_browser.new_context(viewport={"width": 1440, "height": 900})
            cap_page = ctx.new_page()
            _stub_external_fonts(cap_page)
            cap_actor = HumanActor(cap_page)
            _verify_capped_draft_approval_flow(
                cap_page,
                cap_actor,
                expect,
                base_url=handle.base_url,
                capped_tid=capped_tid,
                safety_calls=safety_calls,
            )
            cap_actor.assert_clean_session()
            ctx.close()
        finally:
            srv.should_exit = True
            thread.join(timeout=5.0)

    def test_18_human_x_connect_modal_and_manual_x_fallback(
        self,
        human_studio_server: _StudioServerHandle,
        human_page: tuple[Any, HumanActor],
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        playwright_browser: Any,
    ) -> None:
        """Verify XConnectModal tabs/verify/disconnect, manual X fallback, & multi-tweet links."""
        from playwright.sync_api import expect

        _clear_x_env_vars(monkeypatch)
        page, actor = human_page
        _launch_to_composer(
            page,
            actor,
            expect,
            human_studio_server.base_url,
            "X account connect modal and manual zero-API fallback E2E",
        )

        _verify_x_connect_modal_tabs_and_unconfigured_verify(page, actor, expect)
        _verify_manual_x_fallback_and_multi_tweet_receipt(page, actor, expect)
        _verify_direct_oauth1_keys_connect_and_disconnect(tmp_path, playwright_browser, expect)
        _verify_oauth2_diagnostics_presets_and_manual_complete(
            tmp_path, playwright_browser, monkeypatch, expect
        )
        _verify_connected_oauth2_verify_and_disconnect(tmp_path, playwright_browser, expect)

    def test_19_connected_publish_x_widget_smart_live_default_and_topbar_cta(
        self,
        tmp_path: Path,
        playwright_browser: Any,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Connected OAuth2 account auto-arms live mode, updates handles, & publishes via TopBar."""
        from playwright.sync_api import expect

        _clear_x_env_vars(monkeypatch)
        conn_root = tmp_path / "publish_widget_connected"
        conn_root.mkdir(parents=True, exist_ok=True)
        thread_id = "camp_livewidget01"
        _seed_approved_mixed_media_campaign(conn_root, thread_id)

        token_store = XTokenStore(conn_root / "x_tokens.sqlite")
        token_store.save(
            XOAuth2TokenRecord(
                access_token=f"e2e-oauth2-access-{uuid4().hex}",
                refresh_token=f"e2e-oauth2-refresh-{uuid4().hex}",
                expires_at=time.time() + 3600.0,
                scope="tweet.read tweet.write users.read media.write offline.access",
                user_id="4242",
                username="oauth2_creator",
                name="OAuth2 Creator",
            )
        )

        def _x_handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/2/users/me":
                return httpx.Response(
                    200,
                    json={
                        "data": {
                            "id": "4242",
                            "username": "oauth2_creator",
                            "name": "OAuth2 Creator",
                        }
                    },
                )
            return httpx.Response(404, json={"detail": "Not found"})

        x_client = httpx.AsyncClient(transport=httpx.MockTransport(_x_handler))
        handle, srv, thread = _start_studio_server(
            conn_root,
            env_status=(True, True, True),
            x_http_client=x_client,
        )
        try:
            ctx = playwright_browser.new_context(viewport={"width": 1440, "height": 900})
            page = ctx.new_page()
            _stub_external_fonts(page)
            actor = HumanActor(page)

            _verify_connected_publish_widget_flow(
                page,
                actor,
                expect,
                base_url=handle.base_url,
                thread_id=thread_id,
            )

            actor.assert_clean_session()
            ctx.close()
        finally:
            srv.should_exit = True
            thread.join(timeout=5.0)
            close_thread = threading.Thread(target=lambda: asyncio.run(x_client.aclose()))
            close_thread.start()
            close_thread.join(timeout=5.0)

    def test_20_disconnected_dry_run_exposes_direct_live_publish_and_topbar_cta(
        self,
        human_studio_server: _StudioServerHandle,
        human_page: tuple[Any, HumanActor],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Disconnected Dry-Run mode still exposes Publish Live to X & TopBar Publish to X."""
        from playwright.sync_api import expect

        _clear_x_env_vars(monkeypatch)
        page, actor = human_page
        _launch_to_composer(
            page,
            actor,
            expect,
            human_studio_server.base_url,
            "Disconnected direct live publish buttons E2E",
        )

        # Dry-Run starts ON when disconnected, yet direct Live CTAs remain unmistakably visible
        expect(page.get_by_test_id("dry-run-toggle")).to_have_attribute("aria-checked", "true")
        expect(page.get_by_test_id("publish-x-widget-status")).to_have_text("Dry-Run Mode")
        expect(page.get_by_test_id("publish-x-btn")).to_contain_text("Verify X Dry-Run")

        direct_live_btn = page.get_by_test_id("publish-live-direct-btn")
        topbar_btn = page.get_by_test_id("topbar-publish-x-btn")
        expect(direct_live_btn).to_be_visible()
        expect(direct_live_btn).to_contain_text("Publish Live to X")
        expect(topbar_btn).to_be_visible()
        expect(topbar_btn).to_contain_text("Publish to X")

        # Dry-Run verification shows inline go-live prompt inside receipt
        actor.hover_and_click(page.get_by_test_id("publish-x-btn"))
        expect(page.get_by_test_id("publish-receipt")).to_contain_text(
            "Dry-Run verified", timeout=6_000
        )
        expect(page.get_by_test_id("dry-run-go-live-prompt")).to_contain_text(
            "Ready to go live — click Publish Live to X"
        )

        # Storyboard mirrors compact Publish Live button while Dry-Run is ON
        actor.hover_and_click(page.get_by_test_id("tab-storyboard"))
        expect(page.get_by_test_id("storyboard-publish-live-btn")).to_be_visible()
        actor.hover_and_click(page.get_by_test_id("tab-composer"))

        # Clicking Publish Live to X or TopBar Publish to X opens PublishModal directly!
        actor.hover_and_click(direct_live_btn)
        expect(page.get_by_test_id("publish-confirm-modal")).to_be_visible()
        expect(page.get_by_test_id("cancel-live-publish-btn")).to_be_focused()
        page.keyboard.press("Escape")
        expect(page.get_by_test_id("publish-confirm-modal")).to_be_hidden()

        actor.hover_and_click(topbar_btn)
        expect(page.get_by_test_id("publish-confirm-modal")).to_be_visible()
        actor.hover_and_click(page.get_by_test_id("confirm-live-publish-btn"))
        expect(page.get_by_test_id("topbar-published-link")).to_contain_text(
            "Published on X", timeout=6_000
        )

    def test_21_narrow_viewport_900x800_publish_widget_and_topbar_unclipped(
        self,
        human_studio_server: _StudioServerHandle,
        human_page: tuple[Any, HumanActor],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """At 900x800 (< lg), TopBar Publish CTA and Publish to X widget scroll unclipped."""
        from playwright.sync_api import expect

        _clear_x_env_vars(monkeypatch)
        page, actor = human_page
        page.set_viewport_size({"width": 900, "height": 800})
        _launch_to_composer(
            page,
            actor,
            expect,
            human_studio_server.base_url,
            "Narrow 900x800 unclipped publish widget check",
        )

        # TopBar Publish to X pill is visible inside the 900px viewport with zero horizontal clip
        topbar_btn = page.get_by_test_id("topbar-publish-x-btn")
        expect(topbar_btn).to_be_visible()
        topbar_box = topbar_btn.bounding_box()
        assert topbar_box is not None
        assert topbar_box["x"] >= 0
        assert topbar_box["x"] + topbar_box["width"] <= 900
        assert topbar_box["y"] >= 0
        assert topbar_box["y"] + topbar_box["height"] <= 60

        overflow_px = page.evaluate(
            "() => document.documentElement.scrollWidth - window.innerWidth"
        )
        assert overflow_px <= 2, f"Unexpected horizontal overflow at 900px: {overflow_px}px"

        # Publish to X widget and its buttons scroll cleanly into view without clipping
        widget = page.get_by_test_id("publish-x-widget")
        direct_live_btn = page.get_by_test_id("publish-live-direct-btn")
        direct_live_btn.scroll_into_view_if_needed()
        expect(widget).to_be_visible()
        expect(direct_live_btn).to_be_visible()
        btn_box = direct_live_btn.bounding_box()
        assert btn_box is not None
        assert btn_box["height"] > 24
        assert btn_box["y"] >= 0
        assert btn_box["y"] + btn_box["height"] <= 800

        # Both direct widget CTA and TopBar CTA open PublishModal cleanly on 900x800
        actor.hover_and_click(direct_live_btn)
        expect(page.get_by_test_id("publish-confirm-modal")).to_be_visible()
        page.keyboard.press("Escape")
        expect(page.get_by_test_id("publish-confirm-modal")).to_be_hidden()

        actor.hover_and_click(topbar_btn)
        expect(page.get_by_test_id("publish-confirm-modal")).to_be_visible()
        page.keyboard.press("Escape")
        expect(page.get_by_test_id("publish-confirm-modal")).to_be_hidden()
