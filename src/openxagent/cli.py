"""Typer CLI — studio server, campaign run, checkpoint status, replay, budget, doctor.

Supports dual providers (OpenRouter + Direct Google Gemini API), maximum
default thinking level (``max``), latest Google Omni video
(``google/gemini-omni-1.2-flash``), and full ``ToolRegistry`` wiring
(XSearchTool, OpenRouter + Gemini image/video adapters, local fallbacks, and
XPublisher).
"""

from __future__ import annotations

import argparse
import asyncio
from contextlib import suppress
import json
from pathlib import Path
import sys
from typing import TYPE_CHECKING, Annotated, Any, cast
from uuid import uuid4

from dotenv import load_dotenv
import typer

from openxagent import __version__
from openxagent._paths import resolve_config_dir, resolve_prompts_dir
from openxagent.config.loader import get_config, validate_changelog
from openxagent.graph.checkpointer import (
    create_sqlite_checkpointer,
    list_checkpoint_threads,
)
from openxagent.settings import (
    LLMProvider,
    ThinkingLevel,
    get_settings,
    resolve_data_path,
    resolve_gemini_api_key,
    resolve_openrouter_api_key,
    resolve_x_bearer_token,
)

if TYPE_CHECKING:
    from openxagent.tools.registry import ToolRegistry

app = typer.Typer(
    name="openxagent",
    help=(
        f"openxagent v{__version__} — X-only AI Content Studio CLI "
        "(Gemini 4 Neon + Nano Banana 3 + Gemini Omni 1.2 Flash)."
    ),
    no_args_is_help=True,
)


@app.callback()
def _init_env() -> None:
    """Propagate .env secrets and HTTPS_PROXY before running any CLI command."""
    load_dotenv(override=False)


_VALID_PROVIDERS: frozenset[str] = frozenset({"openrouter", "gemini"})
_VALID_THINKING_LEVELS: frozenset[str] = frozenset(
    {"minimal", "low", "medium", "high", "xhigh", "max"}
)
_LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})


def _build_cli_tool_registry(
    *,
    gateway: object,
    tracker: object,
    thread_id: str,
    image_model: str,
    video_model: str,
    drafts_dir: Path | None = None,
) -> object:
    """Wire real search, image, video, fallback, and publishing tools for CLI runs."""
    from openxagent.tools.images.gemini_image import GeminiImageAdapter  # noqa: PLC0415
    from openxagent.tools.images.llm_image_gen import LLMImageAdapter  # noqa: PLC0415
    from openxagent.tools.images.openrouter_image import OpenRouterImageAdapter  # noqa: PLC0415
    from openxagent.tools.publishing.x import XPublisher  # noqa: PLC0415
    from openxagent.tools.registry import ToolRegistry  # noqa: PLC0415
    from openxagent.tools.search.x_search import XSearchTool  # noqa: PLC0415
    from openxagent.tools.videos.ffmpeg_video_gen import FFmpegVideoAdapter  # noqa: PLC0415
    from openxagent.tools.videos.gemini_video import GeminiVideoAdapter  # noqa: PLC0415
    from openxagent.tools.videos.openrouter_video import OpenRouterVideoAdapter  # noqa: PLC0415

    registry = ToolRegistry()
    settings = get_settings()
    or_key = resolve_openrouter_api_key(settings)
    gemini_key = resolve_gemini_api_key(settings)
    base_drafts = drafts_dir or resolve_data_path(settings.drafts_dir, "drafts")
    images_dir = base_drafts / "images"
    videos_dir = base_drafts / "videos"

    with suppress(Exception):
        registry.register(XSearchTool(cost_tracker=tracker, thread_id=thread_id))
    with suppress(Exception):
        registry.register(
            OpenRouterImageAdapter(
                api_key=or_key,
                model=image_model,
                cost_tracker=tracker,
                thread_id=thread_id,
                output_dir=images_dir,
            )
        )
    with suppress(Exception):
        registry.register(
            OpenRouterVideoAdapter(
                api_key=or_key,
                model=video_model,
                cost_tracker=tracker,
                thread_id=thread_id,
                output_dir=videos_dir,
            )
        )
    with suppress(Exception):
        registry.register(
            GeminiImageAdapter(
                api_key=gemini_key,
                model=image_model,
                cost_tracker=tracker,
                thread_id=thread_id,
                output_dir=images_dir,
            )
        )
    with suppress(Exception):
        registry.register(
            GeminiVideoAdapter(
                api_key=gemini_key,
                model=video_model,
                cost_tracker=tracker,
                thread_id=thread_id,
                output_dir=videos_dir,
            )
        )
    with suppress(Exception):
        registry.register(LLMImageAdapter(gateway=gateway, output_dir=images_dir))  # type: ignore[arg-type]
    with suppress(Exception):
        registry.register(FFmpegVideoAdapter(gateway=gateway, output_dir=videos_dir))  # type: ignore[arg-type]
    with suppress(Exception):
        registry.register(XPublisher())
    return registry


@app.command()
def serve(
    host: Annotated[str, typer.Option("--host", help="Bind address")] = "127.0.0.1",
    port: Annotated[int, typer.Option("--port", help="HTTP/WS port")] = 8000,
    reload: Annotated[bool, typer.Option("--reload", help="Auto-reload on code changes")] = False,
    allow_unauthenticated_lan: Annotated[
        bool,
        typer.Option(
            "--allow-unauthenticated-lan",
            help=(
                "Explicitly allow binding a non-loopback host without OPENXAGENT_STUDIO_API_TOKEN"
            ),
        ),
    ] = False,
) -> None:
    """Launch the FastAPI + React X Studio web server."""
    normalized_host = host.strip().lower().strip("[]")
    if normalized_host not in _LOOPBACK_HOSTS:
        settings = get_settings()
        if not settings.studio_api_token.strip() and not allow_unauthenticated_lan:
            typer.echo(
                f"Error: Refusing to bind non-loopback host '{host}' without "
                "OPENXAGENT_STUDIO_API_TOKEN set. Set OPENXAGENT_STUDIO_API_TOKEN to protect "
                "API and WebSocket routes, or pass --allow-unauthenticated-lan to "
                "explicitly override.",
                err=True,
            )
            raise typer.Exit(code=2)

    import uvicorn  # noqa: PLC0415

    uvicorn.run(
        "openxagent.web.app:create_app",
        factory=True,
        host=host,
        port=port,
        reload=reload,
    )


@app.command()
def status(
    db_path: Annotated[
        str | None,
        typer.Option("--db", help="Path to SQLite checkpoint DB"),
    ] = None,
) -> None:
    """List persisted campaign checkpoint thread IDs."""
    settings = get_settings()
    target = (
        Path(db_path)
        if db_path
        else resolve_data_path(settings.checkpointer.sqlite_path, "checkpoints.sqlite")
    )
    threads = list_checkpoint_threads(target)
    if not threads:
        typer.echo(f"No checkpoints found in {target}.")
        return
    typer.echo(f"Checkpoints in {target} ({len(threads)} thread(s)):")
    for tid in threads:
        typer.echo(f"  - {tid}")


def inspect_thread(db_path: Path, thread_id: str) -> dict[str, Any]:
    """Read the latest checkpointed state for *thread_id* without invoking LLMs."""
    saver = create_sqlite_checkpointer(db_path)
    try:
        tup = saver.get_tuple({"configurable": {"thread_id": thread_id}})
        if tup is None:
            return {"thread_id": thread_id, "found": False}
        channel_values = tup.checkpoint.get("channel_values", {})
        draft = channel_values.get("current_draft")
        critic_history = channel_values.get("critic_history") or []
        safety = channel_values.get("safety_report")
        topic = channel_values.get("topic_proposal")
        return {
            "thread_id": thread_id,
            "found": True,
            "checkpoint_id": tup.checkpoint.get("id"),
            "user_demand": channel_values.get("user_demand"),
            "topic_title": getattr(topic, "title", None),
            "tweet_count": len(draft.x_thread.thread_posts) if draft is not None else 0,
            "critic_score": critic_history[-1].overall_score if critic_history else None,
            "safety_action": getattr(safety, "recommended_action", None),
            "human_approved": channel_values.get("human_approved"),
            "published": bool(channel_values.get("published")),
            "iteration_count": channel_values.get("iteration_count"),
        }
    finally:
        saver.conn.close()


@app.command()
def replay(
    thread_id: Annotated[
        str | None,
        typer.Argument(help="Thread ID to inspect (omit to list all checkpoint threads)"),
    ] = None,
    db_path: Annotated[
        str | None,
        typer.Option(
            "--db",
            help="Path to SQLite checkpoint DB (defaults to settings.checkpointer.sqlite_path)",
        ),
    ] = None,
) -> None:
    """Inspect a persisted SQLite checkpoint thread or list all threads."""
    settings = get_settings()
    target = (
        Path(db_path)
        if db_path
        else resolve_data_path(settings.checkpointer.sqlite_path, "checkpoints.sqlite")
    )
    if not thread_id:
        threads = list_checkpoint_threads(target)
        typer.echo(json.dumps({"db_path": str(target), "threads": threads}, indent=2))
        return
    summary = inspect_thread(target, thread_id)
    typer.echo(json.dumps(summary, indent=2))
    if not summary.get("found"):
        raise typer.Exit(code=1)


def replay_main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for ``openxagent-replay``."""
    parser = argparse.ArgumentParser(
        prog="openxagent-replay",
        description="Inspect or list persisted openxagent SQLite checkpoints.",
    )
    parser.add_argument("thread_id", nargs="?", help="Thread ID to inspect")
    parser.add_argument(
        "--db",
        default=None,
        help="Path to SQLite checkpoint DB (defaults to settings.checkpointer.sqlite_path)",
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    db_path = (
        Path(args.db)
        if args.db
        else resolve_data_path(settings.checkpointer.sqlite_path, "checkpoints.sqlite")
    )

    if not args.thread_id:
        threads = list_checkpoint_threads(db_path)
        typer.echo(json.dumps({"db_path": str(db_path), "threads": threads}, indent=2))
        return 0

    summary = inspect_thread(db_path, args.thread_id)
    typer.echo(json.dumps(summary, indent=2))
    return 0 if summary.get("found") else 1


@app.command()
def budget(
    ledger_path: Annotated[
        str | None,
        typer.Option("--ledger", help="Path to SQLite cost ledger DB"),
    ] = None,
) -> None:
    """Display cumulative spend against the global budget cap."""
    from openxagent.observability.cost import CostTracker  # noqa: PLC0415

    settings = get_settings()
    path = (
        Path(ledger_path)
        if ledger_path
        else resolve_data_path(settings.cost_ledger_path, "cost_ledger.sqlite")
    )
    tracker = CostTracker(db_path=path, global_cap_usd=settings.global_cost_cap_usd)
    spend = tracker.get_global_spend() if hasattr(tracker, "get_global_spend") else 0.0
    cap = (
        tracker.get_global_cap()
        if hasattr(tracker, "get_global_cap")
        else settings.global_cost_cap_usd
    )
    remaining = max(0.0, cap - spend)
    typer.echo(
        json.dumps(
            {
                "ledger_path": str(path),
                "global_spend_usd": round(spend, 6),
                "global_cap_usd": round(cap, 2),
                "remaining_usd": round(remaining, 6),
            },
            indent=2,
        )
    )


@app.command()
def doctor() -> None:
    """Verify configs, prompt lockfile, runtime settings, and credentials presence."""
    from openxagent.llm.prompts import PromptLoader  # noqa: PLC0415

    settings = get_settings()
    config_dir = resolve_config_dir()
    prompts_dir = resolve_prompts_dir("v1.0")
    issues: list[str] = []

    # 1. Config domain validation
    for domain in ("default", "routing", "thresholds", "models", "visual-providers"):
        try:
            get_config(domain)
        except Exception as exc:
            issues.append(f"config:{domain} failed: {exc}")

    missing_cl = validate_changelog()
    if missing_cl:
        issues.append(f"CHANGELOG-config.md missing entries: {missing_cl}")

    # 2. Prompt lockfile validation
    lockfile = config_dir / "prompts.lock.yaml"
    loader = PromptLoader(root=prompts_dir, lockfile=lockfile)
    missing_prompts = PromptLoader.validate_lockfile(lockfile, prompts_dir)
    if missing_prompts:
        issues.append(f"Missing prompt files: {missing_prompts}")
    else:
        for pid in loader._load_lockfile():
            try:
                loader.load(pid)
            except Exception as exc:
                issues.append(f"prompt:{pid} invalid: {exc}")

    report = {
        "version": __version__,
        "python": sys.version.split()[0],
        "llm_provider": settings.llm_provider,
        "thinking_level": settings.thinking_level,
        "models": {
            "reasoning": settings.reasoning_model,
            "image": settings.image_model,
            "video": settings.video_model,
        },
        "global_cost_cap_usd": settings.global_cost_cap_usd,
        "openrouter_key_configured": resolve_openrouter_api_key(settings) is not None,
        "gemini_key_configured": resolve_gemini_api_key(settings) is not None,
        "x_bearer_configured": resolve_x_bearer_token(settings) is not None,
        "checkpoint_db": str(
            resolve_data_path(settings.checkpointer.sqlite_path, "checkpoints.sqlite")
        ),
        "status": "ok" if not issues else "error",
        "issues": issues,
    }
    typer.echo(json.dumps(report, indent=2))
    if issues:
        raise typer.Exit(code=1)


async def _execute_cli_run(
    *,
    demand: str,
    mode: str,
    provider_lit: LLMProvider,
    thinking_lit: ThinkingLevel,
    reasoning_model: str,
    dry_run: bool,
    images: bool,
    video: bool,
    pause_for_topic: bool,
    budget_cap: float,
    config_dir: Path | None = None,
    prompts_dir: Path | None = None,
) -> dict[str, object]:
    """Build and invoke the LangGraph pipeline for ``openxagent run``."""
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
    from openxagent.config.models import ModelsConfig  # noqa: PLC0415
    from openxagent.graph.builder import build_graph  # noqa: PLC0415
    from openxagent.graph.checkpointer import async_sqlite_checkpointer  # noqa: PLC0415
    from openxagent.graph.interrupts import human_checkpoint  # noqa: PLC0415
    from openxagent.llm.gateway import LLMGateway  # noqa: PLC0415
    from openxagent.llm.prompts import PromptLoader  # noqa: PLC0415
    from openxagent.memory.chroma_store import ChromaStore  # noqa: PLC0415
    from openxagent.observability.cost import CostTracker  # noqa: PLC0415
    from openxagent.safety.injection_guard import InjectionGuard  # noqa: PLC0415

    settings = get_settings()
    thread_id = str(uuid4())
    ledger_path = resolve_data_path(settings.cost_ledger_path, "cost_ledger.sqlite")
    checkpoint_path = resolve_data_path(settings.checkpointer.sqlite_path, "checkpoints.sqlite")
    drafts_dir = resolve_data_path(settings.drafts_dir, "drafts")
    chroma_dir = resolve_data_path(settings.chroma_path, "chroma_data")
    chroma_dir.mkdir(parents=True, exist_ok=True)

    tracker = CostTracker(
        db_path=ledger_path,
        global_cap_usd=min(budget_cap, settings.global_cost_cap_usd),
    )
    gateway = LLMGateway(
        cost_tracker=tracker,
        thread_id=thread_id,
        provider=provider_lit,
        model_override=reasoning_model,
        thinking_level=thinking_lit,
    )
    resolved_config_dir = config_dir or resolve_config_dir()
    resolved_prompts_dir = prompts_dir or resolve_prompts_dir("v1.0")
    prompt_loader = PromptLoader(
        root=resolved_prompts_dir,
        lockfile=resolved_config_dir / "prompts.lock.yaml",
    )
    guard = InjectionGuard()
    memory = ChromaStore(persist_directory=str(chroma_dir))
    tools = cast(
        "ToolRegistry",
        _build_cli_tool_registry(
            gateway=gateway,
            tracker=tracker,
            thread_id=thread_id,
            image_model=settings.image_model,
            video_model=settings.video_model,
            drafts_dir=drafts_dir,
        ),
    )
    cfg = get_config("models")
    models_cfg = cfg if isinstance(cfg, ModelsConfig) else None
    rule_engine = _RuleEngine(resolved_config_dir / "routing-v1.0.yaml")
    supervisor = Supervisor(
        rule_engine=rule_engine,
        gateway=gateway,
        cost_cap_usd=budget_cap,
        cost_tracker=tracker,
        thread_id=thread_id,
        models_config=models_cfg,
        safety_agent_enabled=True,
    )

    try:
        async with async_sqlite_checkpointer(checkpoint_path) as checkpointer:
            graph = build_graph(
                supervisor=supervisor,
                scout=Scout(gateway, guard, tools, prompt_loader, models_cfg),
                topic_selector=TopicSelector(gateway, prompt_loader, models_config=models_cfg),
                researcher=Researcher(gateway, memory, tools, prompt_loader, guard, models_cfg),
                writer=Writer(gateway, memory, prompt_loader, guard, models_cfg),
                visual_artist=VisualArtist(
                    gateway, memory, tools, prompt_loader, guard, models_cfg
                ),
                editor=Editor(gateway, prompt_loader, guard, models_cfg),
                critic=Critic(gateway, prompt_loader, models_cfg),
                safety=SafetyAgent(gateway, prompt_loader, guard, memory, models_cfg),
                publisher=Publisher(
                    prompt_loader=prompt_loader,
                    models_config=models_cfg,
                    thread_id=thread_id,
                ),
                guard=guard,
                human_checkpoint_fn=human_checkpoint,
                checkpointer=checkpointer,
            )
            state = {
                "user_demand": demand,
                "thread_id": thread_id,
                "post_mode": mode,
                "llm_provider": provider_lit,
                "reasoning_model": reasoning_model,
                "image_model": settings.image_model,
                "video_model": settings.video_model,
                "thinking_level": thinking_lit,
                "dry_run": dry_run,
                "generate_images": images,
                "generate_video": video,
                "pause_for_topic_selection": pause_for_topic,
                "safety_agent_enabled": True,
                "messages": [],
            }
            out = await graph.ainvoke(
                state,
                {"configurable": {"thread_id": thread_id}, "recursion_limit": 80},
            )
            return {
                "thread_id": thread_id,
                "provider": provider_lit,
                "thinking_level": thinking_lit,
                "published": bool(out.get("published")),
                "interrupted": "__interrupt__" in out,
                "has_draft": out.get("current_draft") is not None,
            }
    finally:
        await tools.aclose()


@app.command()
def run(  # noqa: PLR0917
    demand: Annotated[str, typer.Argument(help="Content demand prompt for X")],
    mode: Annotated[str, typer.Option("--mode", help="'thread' or 'single'")] = "thread",
    provider: Annotated[
        str | None,
        typer.Option("--provider", help="AI provider: 'openrouter' or 'gemini'"),
    ] = None,
    thinking_level: Annotated[
        str | None,
        typer.Option(
            "--thinking-level",
            help="Thinking depth: minimal|low|medium|high|xhigh|max (default: max)",
        ),
    ] = None,
    model: Annotated[
        str | None,
        typer.Option("--model", help="Optional reasoning model slug override"),
    ] = None,
    dry_run: Annotated[bool, typer.Option("--dry-run/--live", help="Dry-run X publish")] = True,
    images: Annotated[bool, typer.Option("--images/--no-images")] = True,
    video: Annotated[bool, typer.Option("--video/--no-video")] = False,
    pause_for_topic: Annotated[bool, typer.Option("--pause-topic/--auto-topic")] = False,
    budget_cap: Annotated[float, typer.Option("--budget-cap", help="Max USD spend")] = 5.0,
) -> None:
    """Launch a single X content campaign run from the command line."""
    if mode not in ("thread", "single"):
        typer.echo("Error: --mode must be 'thread' or 'single'", err=True)
        raise typer.Exit(code=2)

    settings = get_settings()
    resolved_provider = (provider or settings.llm_provider).strip().lower()
    if resolved_provider not in _VALID_PROVIDERS:
        typer.echo("Error: --provider must be 'openrouter' or 'gemini'", err=True)
        raise typer.Exit(code=2)

    resolved_thinking = (thinking_level or settings.thinking_level).strip().lower()
    if resolved_thinking not in _VALID_THINKING_LEVELS:
        typer.echo(
            "Error: --thinking-level must be one of minimal|low|medium|high|xhigh|max",
            err=True,
        )
        raise typer.Exit(code=2)

    summary = asyncio.run(
        _execute_cli_run(
            demand=demand,
            mode=mode,
            provider_lit=cast("LLMProvider", resolved_provider),
            thinking_lit=cast("ThinkingLevel", resolved_thinking),
            reasoning_model=model or settings.reasoning_model,
            dry_run=dry_run,
            images=images,
            video=video,
            pause_for_topic=pause_for_topic,
            budget_cap=budget_cap,
        )
    )
    typer.echo(json.dumps(summary, indent=2))
