"""Live OpenRouter End-to-End verification test (strictly capped at $5.00).

Exercises the full X-only async LangGraph pipeline against live OpenRouter APIs:
    InjectionGuard -> Scout -> TopicSelector -> topic_checkpoint interrupt
    -> Command(resume=TopicSelectionDecision) -> Researcher -> Writer
    -> VisualArtist (Nano Banana 3 PNG + Google Omni 1.2 Flash 4s 720p silent MP4)
    -> Critic (google/gemini-4-neon, no self-eval override)
    -> SafetyAgent (P-21 X-only) -> human_checkpoint interrupt (HMAC + inline edit)
    -> Publisher (X Dry-Run via SideEffectLedger)

Opt-in only (``@pytest.mark.live_llm``) — never executed by default offline CI.
"""

from __future__ import annotations

from functools import partial
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote, urlparse
from uuid import uuid4

from dotenv import load_dotenv
from langgraph.types import Command
from PIL import Image
import pytest

from openxagent.agents import (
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
from openxagent.agents._rule_engine import _RuleEngine
from openxagent.config.loader import get_config
from openxagent.config.models import CostConfig, ModelsConfig
from openxagent.graph.builder import build_graph
from openxagent.graph.checkpointer import async_sqlite_checkpointer
from openxagent.graph.interrupts import human_checkpoint, topic_checkpoint
from openxagent.llm.gateway import LLMGateway
from openxagent.llm.prompts import PromptLoader
from openxagent.memory.chroma_store import ChromaStore
from openxagent.models.publisher import PublishReceipt
from openxagent.models.user import HumanCheckpointDecision, TopicSelectionDecision
from openxagent.observability.cost import CostTracker
from openxagent.safety.injection_guard import InjectionGuard
from openxagent.tools.images.openrouter_image import OpenRouterImageAdapter
from openxagent.tools.notifications import ChannelRegistry, generate_hmac_token
from openxagent.tools.publishing.x import XPublisher
from openxagent.tools.registry import ToolRegistry
from openxagent.tools.videos.openrouter_video import OpenRouterVideoAdapter

if TYPE_CHECKING:
    from openxagent.models.visual import VisualAsset

REPO_ROOT = Path(__file__).resolve().parents[2]
MAX_LIVE_BUDGET_USD = 5.0
X_CHAR_LIMIT = 280

pytestmark = [
    pytest.mark.live_llm,
    pytest.mark.e2e,
    pytest.mark.filterwarnings("ignore:.*ReadOnly.*qualifier.*:UserWarning"),
    pytest.mark.filterwarnings("ignore:Pydantic serializer warnings.*:UserWarning"),
]


def _uri_to_path(uri: str) -> Path:
    """Convert a ``file://`` URI to a local filesystem ``Path``."""
    if uri.startswith("file://"):
        return Path(unquote(urlparse(uri).path))
    return Path(uri)


def _extract_interrupt_payload(result: dict[str, Any]) -> dict[str, Any]:
    """Extract the first LangGraph interrupt payload dict from an invoke result."""
    raw_interrupts = result.get("__interrupt__")
    assert raw_interrupts, f"Expected __interrupt__ in graph output, got keys={sorted(result)}"
    first = raw_interrupts[0]
    val = getattr(first, "value", first)
    assert isinstance(val, dict), f"Expected dict interrupt payload, got {type(val)!r}"
    return val


def _extract_publish_receipt(state_dict: dict[str, Any]) -> PublishReceipt | None:
    """Extract the emitted PublishReceipt from final GraphState messages."""
    for msg in reversed(state_dict.get("messages") or []):
        content = getattr(msg, "content", "")
        if not isinstance(content, str) or '"receipts"' not in content:
            continue
        try:
            data = json.loads(content)
        except json.JSONDecodeError:
            continue
        receipts = data.get("receipts") if isinstance(data, dict) else None
        if isinstance(receipts, list) and receipts:
            return PublishReceipt.model_validate(receipts[0])
    return None


def _probe_mp4_duration(path: Path) -> float | None:
    """Return MP4 duration in seconds using ffprobe when available."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None
    proc = subprocess.run(  # noqa: S603
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return None
    try:
        return float(proc.stdout.strip())
    except ValueError:
        return None


def _build_live_graph(
    *,
    api_key: str,
    thread_id: str,
    cost_tracker: CostTracker,
    images_dir: Path,
    videos_dir: Path,
    checkpointer: Any,
) -> Any:
    """Wire the full real X-only graph with OpenRouter media adapters (no stubs)."""
    gateway = LLMGateway()
    gateway.cost_tracker = cost_tracker
    gateway.thread_id = thread_id

    prompt_loader = PromptLoader(
        root=REPO_ROOT / "prompts" / "v1.0",
        lockfile=REPO_ROOT / "config" / "prompts.lock.yaml",
    )
    guard = InjectionGuard()
    memory = ChromaStore()
    models_cfg_raw = get_config("models")
    models_config = models_cfg_raw if isinstance(models_cfg_raw, ModelsConfig) else None
    assert models_config is not None
    assert models_config.defaults.model == "google/gemini-4-neon"

    tools = ToolRegistry()
    # Register ONLY real OpenRouter media adapters (no SVG/FFmpeg fallback) so
    # any live OpenRouter API / schema defect fails loudly.
    tools.register(
        OpenRouterImageAdapter(
            api_key=api_key,
            cost_tracker=cost_tracker,
            thread_id=thread_id,
            output_dir=images_dir,
        ),
        allowed_for=["visual_artist"],
    )
    tools.register(
        OpenRouterVideoAdapter(
            api_key=api_key,
            cost_tracker=cost_tracker,
            thread_id=thread_id,
            output_dir=videos_dir,
            generate_audio=False,
        ),
        allowed_for=["visual_artist"],
    )

    rule_engine = _RuleEngine(REPO_ROOT / "config" / "routing-v1.0.yaml")
    supervisor = Supervisor(
        rule_engine=rule_engine,
        gateway=gateway,
        cost_cap_usd=MAX_LIVE_BUDGET_USD,
        cost_tracker=cost_tracker,
        thread_id=thread_id,
        models_config=models_config,
    )

    return build_graph(
        supervisor=supervisor,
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
        visual_artist=VisualArtist(
            gateway=gateway,
            memory_store=memory,
            tool_registry=tools,
            prompt_loader=prompt_loader,
            injection_guard=guard,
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
            x_adapter=XPublisher(),
            prompt_loader=prompt_loader,
            models_config=models_config,
            require_safety=True,
            thread_id=thread_id,
        ),
        guard=guard,
        topic_checkpoint_fn=topic_checkpoint,
        human_checkpoint_fn=partial(
            human_checkpoint,
            channel_registry=ChannelRegistry([]),
            platform="x",
        ),
        checkpointer=checkpointer,
    )


def _assert_real_image(asset: VisualAsset) -> tuple[Path, int, int]:
    """Verify Nano Banana 3 output is a real raster image with positive dimensions."""
    assert asset.provider == "openrouter/google/gemini-nano-banana-3"
    assert asset.cost_usd > 0.0
    img_path = _uri_to_path(asset.uri)
    assert img_path.is_file(), f"Generated image missing at {img_path}"
    raw_img = img_path.read_bytes()
    is_valid_magic = (
        raw_img.startswith(b"\x89PNG\r\n\x1a\n")
        or raw_img.startswith(b"\xff\xd8\xff")
        or (raw_img[:4] == b"RIFF" and raw_img[8:12] == b"WEBP")
    )
    assert is_valid_magic, "Nano Banana 3 output must carry valid PNG/JPEG/WEBP magic bytes"
    with Image.open(img_path) as im:
        im.verify()
    with Image.open(img_path) as im:
        width, height = im.size
    assert width > 0 and height > 0, f"Invalid Nano Banana 3 dimensions: {width}x{height}"
    return img_path, width, height


_ACCEPTED_VIDEO_PROVIDERS = frozenset(
    {
        "openrouter/google/gemini-omni-1.2-flash",
        "openrouter/google/veo-3.1-lite",
    }
)


def _assert_real_video(asset: VisualAsset) -> tuple[Path, float | None]:
    """Verify OpenRouter video output (Omni 1.2 Flash or Veo 3.1 Lite fallback) is a real MP4."""
    assert asset.provider in _ACCEPTED_VIDEO_PROVIDERS, (
        f"Unexpected video provider {asset.provider!r}; expected one of "
        f"{sorted(_ACCEPTED_VIDEO_PROVIDERS)}"
    )
    assert asset.cost_usd > 0.0
    vid_path = _uri_to_path(asset.uri)
    assert vid_path.is_file(), f"Generated video missing at {vid_path}"
    raw_vid = vid_path.read_bytes()
    assert len(raw_vid) > 1024, f"Generated MP4 unexpectedly small ({len(raw_vid)} bytes)"
    assert b"ftyp" in raw_vid[:32], "Generated video output must carry valid MP4 ftyp header"
    probed_dur = _probe_mp4_duration(vid_path)
    if probed_dur is not None:
        assert probed_dur >= 2.0, f"Unexpected short MP4 duration: {probed_dur}s"
    return vid_path, probed_dur


def _capture_live_artifacts(
    capture_dir: Path,
    *,
    thread_id: str,
    demand: str,
    final_state: dict[str, Any],
    receipt: PublishReceipt,
    cost_db: Path,
    image_path: Path,
    video_path: Path,
    cost_summary: dict[str, Any],
) -> None:
    """Persist live-run artefacts to *capture_dir* for zero-extra-cost visual verification."""
    capture_dir.mkdir(parents=True, exist_ok=True)
    img_dir = capture_dir / "drafts" / "images"
    vid_dir = capture_dir / "drafts" / "videos"
    img_dir.mkdir(parents=True, exist_ok=True)
    vid_dir.mkdir(parents=True, exist_ok=True)

    dst_img = img_dir / image_path.name
    dst_vid = vid_dir / video_path.name
    shutil.copy2(image_path, dst_img)
    shutil.copy2(video_path, dst_vid)
    shutil.copy2(cost_db, capture_dir / "cost_ledger.sqlite")

    draft = final_state["current_draft"]
    critic = final_state["critic_history"][-1]
    safety = final_state["safety_report"]
    visuals = final_state["visual_assets"]
    topic = final_state["topic_proposal"]
    alternatives = final_state.get("topic_alternatives") or [topic]

    snapshot = {
        "thread_id": thread_id,
        "demand": demand,
        "topic_proposal": topic.model_dump(mode="json"),
        "topic_alternatives": [t.model_dump(mode="json") for t in alternatives],
        "current_draft": draft.model_dump(mode="json"),
        "draft_history": [d.model_dump(mode="json") for d in final_state.get("draft_history", [])],
        "critic": critic.model_dump(mode="json"),
        "safety": safety.model_dump(mode="json"),
        "visual_assets": visuals.model_dump(mode="json"),
        "publish_receipt": receipt.model_dump(mode="json"),
        "cost_summary": cost_summary,
        "image_filename": dst_img.name,
        "video_filename": dst_vid.name,
    }
    (capture_dir / "live_campaign.json").write_text(
        json.dumps(snapshot, indent=2),
        encoding="utf-8",
    )


def _verify_stage2_outputs(
    stage2: dict[str, Any],
) -> tuple[str, list[str], Any, Any, VisualAsset, VisualAsset, Path, int, int, Path, float | None]:
    """Validate Stage 2 (Writer, VisualArtist, Critic, Safety, HITL interrupt)."""
    human_intr = _extract_interrupt_payload(stage2)
    assert human_intr.get("kind") == "human_review", f"Expected human_review, got {human_intr}"
    idem_key = str(human_intr.get("idempotency_key") or "")
    assert idem_key

    draft = stage2.get("current_draft")
    assert draft is not None
    posts = list(draft.x_thread.thread_posts)
    assert len(posts) >= 1
    assert all(len(p) <= X_CHAR_LIMIT for p in posts)

    last_critic = (stage2.get("critic_history") or [])[-1]
    assert last_critic.trace.cost.model_id == "google/gemini-4-neon"

    safety_report = stage2.get("safety_report")
    assert safety_report is not None and safety_report.passed is True

    visual_assets = stage2.get("visual_assets")
    assert visual_assets is not None
    image_assets = [a for a in visual_assets.assets if a.kind == "image"]
    video_assets = [a for a in visual_assets.assets if a.kind == "video"]
    assert len(image_assets) == 1 and len(video_assets) == 1

    img_path, width, height = _assert_real_image(image_assets[0])
    vid_path, probed_dur = _assert_real_video(video_assets[0])
    return (
        idem_key,
        posts,
        last_critic,
        safety_report,
        image_assets[0],
        video_assets[0],
        img_path,
        width,
        height,
        vid_path,
        probed_dur,
    )


def _tweak_first_post(posts: list[str]) -> list[str]:
    """Apply a small inline user edit to post 0 while keeping <= 280 chars."""
    tweaked = list(posts)
    suffix = " #AIEngineering"
    if suffix.lower() not in tweaked[0].lower() and len(tweaked[0]) + len(suffix) <= X_CHAR_LIMIT:
        tweaked[0] = tweaked[0] + suffix
    return tweaked


@pytest.mark.asyncio
async def test_live_openrouter_full_x_pipeline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Run the complete X-only async LangGraph pipeline against live OpenRouter (< $5.00)."""
    load_dotenv()
    api_key = (
        os.environ.get("OPENXAGENT_OPENROUTER_API_KEY")
        or os.environ.get("PRED17_OPENROUTER_API_KEY")
        or os.environ.get("OPENROUTER_API_KEY")
        or ""
    ).strip()
    if not api_key:
        pytest.skip("OPENROUTER_API_KEY / OPENXAGENT_OPENROUTER_API_KEY not configured")

    monkeypatch.setenv("OPENROUTER_API_KEY", api_key)
    monkeypatch.setenv("OPENXAGENT_OPENROUTER_API_KEY", api_key)
    monkeypatch.setenv("OPENXAGENT_COST_CAP_USD", str(MAX_LIVE_BUDGET_USD))
    monkeypatch.setenv("OPENXAGENT_GLOBAL_COST_CAP_USD", str(MAX_LIVE_BUDGET_USD))

    thread_id = f"live-e2e-{uuid4().hex[:10]}"
    demand = (
        "Write a crisp 4-post X thread explaining why deterministic state machines "
        "beat unconstrained loops for reliable multi-agent AI engineering."
    )
    cost_db = tmp_path / "cost_ledger.sqlite"
    cost_cfg = CostConfig(
        per_run_cap_usd=MAX_LIVE_BUDGET_USD,
        warn_pct=0.80,
        expected_per_run_min_usd=0.05,
        expected_per_run_max_usd=MAX_LIVE_BUDGET_USD,
    )
    cost_tracker = CostTracker(config=cost_cfg, db_path=cost_db, global_cap_usd=MAX_LIVE_BUDGET_USD)
    cfg: dict[str, Any] = {"configurable": {"thread_id": thread_id}, "recursion_limit": 80}

    async with async_sqlite_checkpointer(tmp_path / "checkpoints.sqlite") as checkpointer:
        graph = _build_live_graph(
            api_key=api_key,
            thread_id=thread_id,
            cost_tracker=cost_tracker,
            images_dir=tmp_path / "drafts" / "images",
            videos_dir=tmp_path / "drafts" / "videos",
            checkpointer=checkpointer,
        )
        initial_state: dict[str, Any] = {
            "thread_id": thread_id,
            "user_demand": demand,
            "post_mode": "thread",
            "pause_for_topic_selection": True,
            "generate_images": True,
            "generate_video": True,
            "image_count": 1,
            "safety_agent_enabled": True,
            "dry_run": True,
            "messages": [],
            "iteration_count": {
                "editor_critic": 0,
                "researcher": 0,
                "human_editor": 0,
                "safety": 0,
            },
        }
        stage1 = dict(await graph.ainvoke(initial_state, cfg))
        topic_intr = _extract_interrupt_payload(stage1)
        assert topic_intr.get("kind") == "topic_selection"
        assert len(topic_intr.get("alternatives") or []) >= 1

        stage2 = dict(
            await graph.ainvoke(Command(resume=TopicSelectionDecision(selected_index=0)), cfg)
        )
        (
            idem_key,
            posts,
            last_critic,
            safety_report,
            img_asset,
            vid_asset,
            img_path,
            width,
            height,
            vid_path,
            probed_dur,
        ) = _verify_stage2_outputs(stage2)

        tweaked_posts = _tweak_first_post(posts)
        decision = HumanCheckpointDecision(
            approved=True,
            hmac_token=generate_hmac_token(
                idem_key,
                thread_id=thread_id,
                decision="approve",
            ),
            edited_posts=tweaked_posts,
        )
        final_state = dict(await graph.ainvoke(Command(resume=decision), cfg))
        assert final_state.get("human_approved") is True
        assert final_state.get("published") is True
        assert final_state["current_draft"].x_thread.thread_posts == tweaked_posts

        receipt = _extract_publish_receipt(final_state)
        assert receipt is not None
        assert receipt.platform == "x" and receipt.status == "dry_run_ok"
        assert receipt.idempotency_key

    global_summary = cost_tracker.get_global_summary()
    total_usd = float(global_summary["global_spend_usd"])
    by_modality: dict[str, float] = dict(global_summary["by_modality"])
    by_model: dict[str, float] = dict(global_summary["by_model"])
    assert 0.0 < total_usd < MAX_LIVE_BUDGET_USD
    assert by_modality.get("text", 0.0) > 0.0
    assert by_modality.get("image", 0.0) > 0.0
    assert by_modality.get("video", 0.0) > 0.0

    reloaded = CostTracker(config=cost_cfg, db_path=cost_db, global_cap_usd=MAX_LIVE_BUDGET_USD)
    assert abs(reloaded.get_global_spend() - total_usd) < 1e-6

    capture_env = os.environ.get("OPENXAGENT_LIVE_CAPTURE_DIR", "").strip()
    if capture_env:
        _capture_live_artifacts(
            Path(capture_env),
            thread_id=thread_id,
            demand=demand,
            final_state=final_state,
            receipt=receipt,
            cost_db=cost_db,
            image_path=img_path,
            video_path=vid_path,
            cost_summary=global_summary,
        )

    sys.stdout.write(
        "\nLIVE OPENROUTER E2E SUMMARY:\n"
        f"  thread_id={thread_id}\n"
        f"  posts={len(tweaked_posts)} (max_len={max(len(p) for p in tweaked_posts)})\n"
        f"  critic={last_critic.overall_score}/100 ({last_critic.quality_band}, "
        f"model={last_critic.trace.cost.model_id})\n"
        f"  safety=passed:{safety_report.passed} risk={safety_report.risk_score}\n"
        f"  image={img_path.name} ({img_asset.mime_type} {width}x{height}, "
        f"${img_asset.cost_usd:.4f})\n"
        f"  video={vid_path.name} ({vid_asset.mime_type} dur={probed_dur}s, "
        f"${vid_asset.cost_usd:.4f})\n"
        f"  receipt={receipt.status} key={receipt.idempotency_key}\n"
        f"  cost_tracker_total=${total_usd:.6f} / ${MAX_LIVE_BUDGET_USD:.2f}\n"
        f"  by_modality={by_modality}\n"
        f"  by_model={by_model}\n"
        f"  call_count={len(cost_tracker.list_calls())}\n"
    )
