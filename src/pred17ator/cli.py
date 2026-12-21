"""Typer CLI — studio server, campaign run, checkpoint status, budget, doctor.

Fixes audit C-09: replaces the 5-line docstring stub with a real Typer CLI
matching ``pyproject.toml`` ``pred17ator = "pred17ator.cli:app"``.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import sys
from typing import Annotated
from uuid import uuid4

import typer

from pred17ator.config.loader import get_config, validate_changelog
from pred17ator.graph.checkpointer import list_checkpoint_threads
from pred17ator.settings import get_settings

app = typer.Typer(
    name="pred17ator",
    help="pred17ator — X-only AI Content Studio CLI (Gemini 4 Neon + Nano Banana 3 + Veo 3.1).",
    no_args_is_help=True,
)


@app.command()
def serve(
    host: Annotated[str, typer.Option("--host", help="Bind address")] = "127.0.0.1",
    port: Annotated[int, typer.Option("--port", help="HTTP/WS port")] = 8000,
    reload: Annotated[bool, typer.Option("--reload", help="Auto-reload on code changes")] = False,
) -> None:
    """Launch the FastAPI + React X Studio web server."""
    import uvicorn  # noqa: PLC0415

    uvicorn.run(
        "pred17ator.web.app:create_app",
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
    target = Path(db_path or settings.checkpointer.sqlite_path)
    threads = list_checkpoint_threads(target)
    if not threads:
        typer.echo(f"No checkpoints found in {target}.")
        return
    typer.echo(f"Checkpoints in {target} ({len(threads)} thread(s)):")
    for tid in threads:
        typer.echo(f"  - {tid}")


@app.command()
def budget(
    ledger_path: Annotated[
        str | None,
        typer.Option("--ledger", help="Path to SQLite cost ledger DB"),
    ] = None,
) -> None:
    """Display cumulative OpenRouter spend against the global budget cap."""
    from pred17ator.observability.cost import CostTracker  # noqa: PLC0415

    settings = get_settings()
    path = Path(ledger_path or settings.cost_ledger_path)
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
    from pred17ator.llm.prompts import PromptLoader  # noqa: PLC0415

    settings = get_settings()
    repo_root = Path(__file__).resolve().parents[2]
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
    prompts_dir = repo_root / "prompts" / "v1.0"
    lockfile = repo_root / "config" / "prompts.lock.yaml"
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
        "python": sys.version.split()[0],
        "models": {
            "reasoning": settings.reasoning_model,
            "image": settings.image_model,
            "video": settings.video_model,
        },
        "global_cost_cap_usd": settings.global_cost_cap_usd,
        "openrouter_key_configured": bool(settings.openrouter_api_key.strip()),
        "x_bearer_configured": bool(settings.x_bearer_token.strip()),
        "checkpoint_db": settings.checkpointer.sqlite_path,
        "status": "ok" if not issues else "error",
        "issues": issues,
    }
    typer.echo(json.dumps(report, indent=2))
    if issues:
        raise typer.Exit(code=1)


@app.command()
def run(  # noqa: PLR0917
    demand: Annotated[str, typer.Argument(help="Content demand prompt for X")],
    mode: Annotated[str, typer.Option("--mode", help="'thread' or 'single'")] = "thread",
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

    repo_root = Path(__file__).resolve().parents[2]

    async def _exec() -> dict[str, object]:
        from pred17ator.agents import (  # noqa: PLC0415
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
        from pred17ator.agents._rule_engine import _RuleEngine  # noqa: PLC0415
        from pred17ator.config.models import ModelsConfig  # noqa: PLC0415
        from pred17ator.graph.builder import build_graph  # noqa: PLC0415
        from pred17ator.graph.checkpointer import async_sqlite_checkpointer  # noqa: PLC0415
        from pred17ator.graph.interrupts import human_checkpoint  # noqa: PLC0415
        from pred17ator.llm.gateway import LLMGateway  # noqa: PLC0415
        from pred17ator.llm.prompts import PromptLoader  # noqa: PLC0415
        from pred17ator.memory.chroma_store import ChromaStore  # noqa: PLC0415
        from pred17ator.observability.cost import CostTracker  # noqa: PLC0415
        from pred17ator.safety.injection_guard import InjectionGuard  # noqa: PLC0415
        from pred17ator.tools.registry import ToolRegistry  # noqa: PLC0415

        settings = get_settings()
        thread_id = str(uuid4())

        tracker = CostTracker(
            db_path=Path(settings.cost_ledger_path),
            global_cap_usd=min(budget_cap, settings.global_cost_cap_usd),
        )
        gateway = LLMGateway()
        gateway.cost_tracker = tracker
        gateway.thread_id = thread_id

        prompt_loader = PromptLoader(
            root=repo_root / "prompts" / "v1.0",
            lockfile=repo_root / "config" / "prompts.lock.yaml",
        )
        guard = InjectionGuard()
        memory = ChromaStore()
        tools = ToolRegistry()
        cfg = get_config("models")
        models_cfg = cfg if isinstance(cfg, ModelsConfig) else None
        rule_engine = _RuleEngine(repo_root / "config" / "routing-v1.0.yaml")

        supervisor = Supervisor(
            rule_engine=rule_engine,
            gateway=gateway,
            cost_cap_usd=budget_cap,
            cost_tracker=tracker,
            thread_id=thread_id,
            models_config=models_cfg,
            safety_agent_enabled=True,
        )

        async with async_sqlite_checkpointer(settings.checkpointer.sqlite_path) as checkpointer:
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
                "published": bool(out.get("published")),
                "interrupted": "__interrupt__" in out,
                "has_draft": out.get("current_draft") is not None,
            }

    summary = asyncio.run(_exec())
    typer.echo(json.dumps(summary, indent=2))
