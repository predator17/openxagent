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
from uuid import uuid4

from PIL import Image
import pytest
import uvicorn

from pred17ator.models.activity import emit_activity
from pred17ator.models.errors import BudgetExceededError, ErrorEnvelope
from pred17ator.web.app import create_app
from pred17ator.web.manager import CampaignManager
from pred17ator.web.schemas import (
    CampaignConfig,
    CampaignCostDetail,
    CampaignDetail,
    CatalogDefaultsInfo,
    CatalogModelItem,
    MediaAssetItem,
    ProviderModelsResponse,
    PublishReceiptItem,
    RegenerateMediaRequest,
    TopicAlternativeItem,
    utc_now_iso,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Iterator

REPO_ROOT = Path(__file__).resolve().parents[2]
STATIC_DIR = REPO_ROOT / "src" / "pred17ator" / "web" / "static"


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
                        supported_resolutions=["1K", "2K", "4K"],
                        supported_aspect_ratios=["16:9", "1:1", "9:16"],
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
                        supported_durations=[3, 4, 6, 8],
                        has_native_audio=True,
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
                    supported_resolutions=["1K", "2K", "4K"],
                    supported_aspect_ratios=["16:9", "1:1", "9:16"],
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
                    supported_durations=[3, 4, 6, 8],
                    has_native_audio=True,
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


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _start_studio_server(
    tmp_path: Path,
    *,
    env_status: tuple[bool, bool, bool] = (True, True, False),
    resume_next_by_thread: dict[str, str] | None = None,
) -> tuple[_StudioServerHandle, uvicorn.Server, threading.Thread]:
    drafts_dir = tmp_path / "drafts"
    drafts_dir.mkdir(parents=True, exist_ok=True)
    catalog = _FakeModelCatalogService()
    executed_nodes: dict[str, list[str]] = {}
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

    async def _fake_image_gen(
        req: RegenerateMediaRequest,
        thread_id: str,
        target_drafts: Path,
    ) -> MediaAssetItem:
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
        filename = f"{asset_id}_regen.png"
        (images_dir / filename).write_bytes(_make_png_bytes((16, 185, 129)))
        return MediaAssetItem(
            asset_id=asset_id,
            kind="image",
            url=f"/api/media/images/{filename}",
            filename=filename,
            mime_type="image/png",
            width_px=640,
            height_px=360,
            prompt=req.prompt,
            style=req.style,
            aspect_ratio=req.aspect_ratio,
            provider="openrouter/google/gemini-nano-banana-3",
            cost_usd=0.025,
            attached_tweet_index=req.attached_tweet_index,
        )

    async def _fake_video_gen(
        req: RegenerateMediaRequest,
        thread_id: str,
        target_drafts: Path,
    ) -> MediaAssetItem:
        dur = float(req.duration_s or 4)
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
            aspect_ratio=req.aspect_ratio,
            provider="openrouter/google/gemini-omni-1.2-flash",
            cost_usd=0.28,
            attached_tweet_index=req.attached_tweet_index,
        )

    async def _fake_x_publish(
        campaign: CampaignDetail,
        dry_run: bool,
        idempotency_key: str,
    ) -> PublishReceiptItem:
        _ = campaign
        return PublishReceiptItem(
            platform="x",
            external_id="dry-run-ok" if dry_run else "1900000000000000777",
            url=None if dry_run else "https://x.com/pred17ator/status/1900000000000000777",
            status="dry_run_ok" if dry_run else "published",
            dry_run=dry_run,
            idempotency_key=idempotency_key,
            published_at=utc_now_iso(),
            tweet_urls=[] if dry_run else ["https://x.com/pred17ator/status/1900000000000000777"],
        )

    manager = CampaignManager(
        campaigns_db_path=tmp_path / "campaigns.sqlite",
        checkpoints_db_path=tmp_path / "checkpoints.sqlite",
        cost_ledger_db_path=tmp_path / "cost_ledger.sqlite",
        drafts_dir=drafts_dir,
        global_budget_cap_usd=5.0,
        catalog_service=catalog,
        graph_factory=_graph_factory,
        polish_fn=_fake_polish,
        image_generator=_fake_image_gen,
        video_generator=_fake_video_gen,
        x_publish_fn=_fake_x_publish,
        env_status_fn=lambda: env_status,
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
        _StudioServerHandle(f"http://127.0.0.1:{port}", manager, catalog, executed_nodes),
        server,
        thread,
    )


@pytest.fixture(scope="module")
def human_studio_server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[_StudioServerHandle]:
    """Module-scoped real Uvicorn + compiled React SPA server for fast 12-scenario E2E."""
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
    """Launch a single Chromium browser instance shared across the 12 human scenarios."""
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


# ---------------------------------------------------------------------------
# 12 Genuine Human-Mimicking Playwright GUI E2E Scenarios
# ---------------------------------------------------------------------------


@pytest.mark.ui
class TestHybridXStudioHumanE2E:
    """12 human-interaction browser scenarios across every Studio feature."""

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
