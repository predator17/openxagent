"""Checkpoint inspection & replay utility (``pred17ator-replay``).

Fixes audit C-09: satisfies ``pyproject.toml`` ``[project.scripts]`` entry
``pred17ator-replay = "pred17ator.scripts.replay_run:main"``.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from pred17ator.graph.checkpointer import (
    create_sqlite_checkpointer,
    list_checkpoint_threads,
)
from pred17ator.settings import get_settings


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


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for ``pred17ator-replay``."""
    parser = argparse.ArgumentParser(
        prog="pred17ator-replay",
        description="Inspect or list persisted pred17ator SQLite checkpoints.",
    )
    parser.add_argument("thread_id", nargs="?", help="Thread ID to inspect")
    parser.add_argument(
        "--db",
        default=None,
        help="Path to SQLite checkpoint DB (defaults to settings.checkpointer.sqlite_path)",
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    db_path = Path(args.db or settings.checkpointer.sqlite_path)

    if not args.thread_id:
        threads = list_checkpoint_threads(db_path)
        print(json.dumps({"db_path": str(db_path), "threads": threads}, indent=2))  # noqa: T201
        return 0

    summary = inspect_thread(db_path, args.thread_id)
    print(json.dumps(summary, indent=2))  # noqa: T201
    return 0 if summary.get("found") else 1


if __name__ == "__main__":
    raise SystemExit(main())
