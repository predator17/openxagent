"""Comprehensive unit tests for CLI commands and checkpoint replay utility.

Covers:
    - ``openxagent.cli``: ``serve``, ``status``, ``budget``, ``doctor`` success
      and failure modes, ``run`` option validation, ``_build_cli_tool_registry``,
      full mocked graph execution, and ``inspect_thread`` / ``replay_main``.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
import json
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, MagicMock, patch

from langgraph.checkpoint.sqlite import SqliteSaver
import pytest
from typer.testing import CliRunner

from openxagent import cli
from openxagent.cli import inspect_thread, replay_main

if TYPE_CHECKING:
    from collections.abc import AsyncIterator
    from pathlib import Path

runner = CliRunner()


def _seed_checkpoint(db_path: Path, thread_id: str, channel_values: dict[str, Any]) -> None:
    """Write a minimal valid LangGraph checkpoint into *db_path*."""
    with SqliteSaver.from_conn_string(str(db_path)) as saver:
        checkpoint = {
            "v": 1,
            "id": "ckpt-001",
            "ts": "2026-12-22T00:00:00+00:00",
            "channel_values": channel_values,
            "channel_versions": dict.fromkeys(channel_values, "1"),
            "versions_seen": {},
            "pending_sends": [],
        }
        metadata: Any = {"source": "input", "step": 1, "writes": {}}
        saver.put(
            {"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}},
            checkpoint,  # type: ignore[arg-type]
            metadata,
            {},
        )


class TestCliServeAndStatus:
    """Cover ``serve`` and populated ``status`` subcommands."""

    def test_serve_invokes_uvicorn_factory(self) -> None:
        with patch("uvicorn.run") as mock_run:
            result = runner.invoke(
                cli.app,
                ["serve", "--host", "127.0.0.1", "--port", "9001", "--reload"],
            )
        assert result.exit_code == 0, result.output
        mock_run.assert_called_once_with(
            "openxagent.web.app:create_app",
            factory=True,
            host="127.0.0.1",
            port=9001,
            reload=True,
        )

    def test_status_lists_populated_threads(self, tmp_path: Path) -> None:
        db_path = tmp_path / "checkpoints.sqlite"
        _seed_checkpoint(db_path, "thread-alpha", {"user_demand": "Alpha topic"})
        _seed_checkpoint(db_path, "thread-beta", {"user_demand": "Beta topic"})

        result = runner.invoke(cli.app, ["status", "--db", str(db_path)])
        assert result.exit_code == 0, result.output
        assert "2 thread(s)" in result.output
        assert "thread-alpha" in result.output
        assert "thread-beta" in result.output

    def test_status_on_empty_db(self, tmp_path: Path) -> None:
        db_path = tmp_path / "empty.sqlite"
        result = runner.invoke(cli.app, ["status", "--db", str(db_path)])
        assert result.exit_code == 0, result.output
        assert "No checkpoints found" in result.output

    def test_budget_on_empty_ledger(self, tmp_path: Path) -> None:
        ledger = tmp_path / "ledger.sqlite"
        result = runner.invoke(cli.app, ["budget", "--ledger", str(ledger)])
        assert result.exit_code == 0, result.output
        payload = json.loads(result.output)
        assert payload["global_spend_usd"] == 0.0
        assert payload["global_cap_usd"] == 5.0

    def test_doctor_command_runs_offline(self) -> None:
        result = runner.invoke(cli.app, ["doctor"])
        assert result.exit_code == 0, result.output
        json_start = result.output.index("{")
        payload = json.loads(result.output[json_start:])
        assert payload["status"] == "ok"
        assert payload["issues"] == []
        assert payload["models"]["reasoning"] == "google/gemini-4-neon"
        assert payload["models"]["image"] == "google/gemini-nano-banana-3"
        assert payload["models"]["video"] == "google/gemini-omni-1.2-flash"
        assert payload["global_cost_cap_usd"] == 5.0


class TestCliDoctorFailurePaths:
    """Cover every failure branch in ``openxagent doctor``."""

    def test_doctor_reports_config_changelog_and_missing_prompts(self) -> None:
        def _failing_get_config(domain: str) -> object:
            if domain == "routing":
                raise RuntimeError("corrupt routing yaml")
            return MagicMock()

        with (
            patch.object(cli, "get_config", side_effect=_failing_get_config),
            patch.object(cli, "validate_changelog", return_value=["routing-v1.0.yaml"]),
            patch(
                "openxagent.llm.prompts.PromptLoader.validate_lockfile",
                return_value=["P-99.missing"],
            ),
        ):
            result = runner.invoke(cli.app, ["doctor"])

        assert result.exit_code == 1
        payload = json.loads(result.output)
        assert payload["status"] == "error"
        assert any("config:routing failed" in issue for issue in payload["issues"])
        assert any("CHANGELOG-config.md missing entries" in issue for issue in payload["issues"])
        assert any("Missing prompt files" in issue for issue in payload["issues"])

    def test_doctor_reports_corrupt_prompt_load(self) -> None:
        with (
            patch.object(cli, "get_config", return_value=MagicMock()),
            patch.object(cli, "validate_changelog", return_value=[]),
            patch(
                "openxagent.llm.prompts.PromptLoader.validate_lockfile",
                return_value=[],
            ),
            patch(
                "openxagent.llm.prompts.PromptLoader._load_lockfile",
                return_value={"P-01.broken": "deadbeef"},
            ),
            patch(
                "openxagent.llm.prompts.PromptLoader.load",
                side_effect=ValueError("sha256 mismatch"),
            ),
        ):
            result = runner.invoke(cli.app, ["doctor"])

        assert result.exit_code == 1
        payload = json.loads(result.output)
        assert payload["status"] == "error"
        assert any("prompt:P-01.broken invalid" in issue for issue in payload["issues"])


class TestCliRunAndToolRegistry:
    """Cover ``_build_cli_tool_registry`` and ``openxagent run`` branches."""

    def test_build_cli_tool_registry_registers_all_tools(self) -> None:
        gateway = MagicMock()
        tracker = MagicMock()
        registry = cli._build_cli_tool_registry(
            gateway=gateway,
            tracker=tracker,
            thread_id="tid-1",
            image_model="google/gemini-nano-banana-3",
            video_model="google/gemini-omni-1.2-flash",
        )
        names = {spec.name for spec in registry.list_tools()}  # type: ignore[attr-defined]
        assert {
            "x.search",
            "openrouter.image",
            "openrouter.video",
            "gemini.image",
            "gemini.video",
            "llm.image_gen",
            "ffmpeg.video",
            "publisher.x",
        }.issubset(names)

    @pytest.mark.parametrize(
        ("args", "expected_err"),
        [
            (["run", "topic", "--mode", "blog"], "--mode must be 'thread' or 'single'"),
            (["run", "topic", "--provider", "anthropic"], "--provider must be 'openrouter'"),
            (["run", "topic", "--thinking-level", "turbo"], "--thinking-level must be one of"),
        ],
    )
    def test_run_rejects_invalid_options(self, args: list[str], expected_err: str) -> None:
        result = runner.invoke(cli.app, args)
        assert result.exit_code == 2
        assert expected_err in result.output

    def test_run_executes_mocked_graph_and_prints_json_summary(self, tmp_path: Path) -> None:
        fake_graph = MagicMock()
        fake_graph.ainvoke = AsyncMock(
            return_value={
                "published": True,
                "current_draft": {"draft_markdown": "Hello X"},
            }
        )

        @asynccontextmanager
        async def _fake_async_sqlite(_path: object) -> AsyncIterator[MagicMock]:
            yield MagicMock()

        from openxagent.config.models import CheckpointerConfig
        from openxagent.settings import Settings

        fake_settings = Settings(
            _env_file=None,
            llm_provider="openrouter",
            thinking_level="max",
            reasoning_model="google/gemini-4-neon",
            image_model="google/gemini-nano-banana-3",
            video_model="google/gemini-omni-1.2-flash",
            cost_ledger_path=str(tmp_path / "cost.sqlite"),
            global_cost_cap_usd=5.0,
            drafts_dir=str(tmp_path / "drafts"),
            chroma_path=str(tmp_path / "chroma"),
            checkpointer=CheckpointerConfig(sqlite_path=str(tmp_path / "ckpt.sqlite")),
        )

        with (
            patch.object(cli, "get_settings", return_value=fake_settings),
            patch("openxagent.graph.checkpointer.async_sqlite_checkpointer", _fake_async_sqlite),
            patch("openxagent.graph.builder.build_graph", return_value=fake_graph) as mock_build,
            patch("openxagent.memory.chroma_store.ChromaStore", return_value=MagicMock()),
        ):
            result = runner.invoke(
                cli.app,
                [
                    "run",
                    "AI workflows on X",
                    "--mode",
                    "single",
                    "--provider",
                    "gemini",
                    "--thinking-level",
                    "max",
                    "--model",
                    "gemini-4-neon",
                    "--no-images",
                    "--video",
                    "--budget-cap",
                    "2.5",
                ],
            )

        assert result.exit_code == 0, result.output
        json_start = result.output.index("{")
        payload = json.loads(result.output[json_start:])
        assert payload["provider"] == "gemini"
        assert payload["thinking_level"] == "max"
        assert payload["published"] is True
        assert payload["interrupted"] is False
        assert payload["has_draft"] is True
        mock_build.assert_called_once()
        invoked_state = fake_graph.ainvoke.call_args.args[0]
        assert invoked_state["post_mode"] == "single"
        assert invoked_state["generate_images"] is False
        assert invoked_state["generate_video"] is True


class TestReplayRunUtility:
    """Cover ``openxagent.cli`` replay helpers (``inspect_thread`` / ``replay_main``)."""

    def test_replay_missing_db_lists_empty(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        rc = replay_main(["--db", str(tmp_path / "missing.sqlite")])
        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["threads"] == []

    def test_inspect_thread_populated_and_missing(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        db_path = tmp_path / "replay.sqlite"
        _seed_checkpoint(
            db_path,
            "thread-full",
            {
                "user_demand": "Ship faster on X",
                "human_approved": True,
                "published": True,
                "iteration_count": 2,
            },
        )

        found = inspect_thread(db_path, "thread-full")
        assert found["found"] is True
        assert found["user_demand"] == "Ship faster on X"
        assert found["published"] is True
        assert found["iteration_count"] == 2

        rc_list = replay_main(["--db", str(db_path)])
        assert rc_list == 0
        list_out = json.loads(capsys.readouterr().out)
        assert "thread-full" in list_out["threads"]

        rc_found = replay_main(["thread-full", "--db", str(db_path)])
        assert rc_found == 0
        assert json.loads(capsys.readouterr().out)["found"] is True

        rc_missing = replay_main(["no-such-thread", "--db", str(db_path)])
        assert rc_missing == 1
        assert json.loads(capsys.readouterr().out)["found"] is False
