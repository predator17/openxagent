"""Unit tests for Settings, NotificationSettings, CLI, and replay_run script.

Verifies:
  - C-10 fix: ``load_notification_settings({})`` succeeds without crashing on smtp_port="".
  - ``Settings`` defaults: $5.00 budget caps, unified OpenRouter models, X-only (no drafts dir).
  - Typer CLI commands ``doctor``, ``status``, ``budget`` run cleanly with $0.00 spend.
  - ``pred17ator.scripts.replay_run`` cleanly lists and inspects SQLite checkpoints.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from typer.testing import CliRunner

from pred17ator.cli import app as cli_app
from pred17ator.config.settings import load_notification_settings
from pred17ator.graph.checkpointer import create_sqlite_checkpointer
from pred17ator.graph.state import GraphState
from pred17ator.scripts.replay_run import main as replay_main
from pred17ator.settings import Settings

if TYPE_CHECKING:
    from pathlib import Path


class TestNotificationSettingsC10Fix:
    def test_empty_env_does_not_crash_on_smtp_port(self) -> None:
        """Audit C-10 regression: empty env must yield default smtp_port=587."""
        settings = load_notification_settings({})
        assert settings.smtp_port == 587
        assert settings.telegram_bot_token == ""
        assert settings.smtp_host == ""

    def test_explicit_smtp_port_parsed(self) -> None:
        settings = load_notification_settings({"PRED17_SMTP_PORT": "2525"})
        assert settings.smtp_port == 2525


class TestApplicationSettings:
    def test_defaults_unified_and_capped_at_5_usd(self, monkeypatch: Any) -> None:
        for var in (
            "PRED17_LLM_PROVIDER",
            "PRED17_THINKING_LEVEL",
            "PRED17_COST_CAP_USD",
            "PRED17_GLOBAL_COST_CAP_USD",
            "PRED17_REASONING_MODEL",
            "PRED17_IMAGE_MODEL",
            "PRED17_VIDEO_MODEL",
            "PRED17_VISUAL_PROVIDER",
            "PRED17_VIDEO_PROVIDER",
            "PRED17_GROK_X_SEARCH_MODEL",
            "PRED17_X_SEARCH_BACKEND",
        ):
            monkeypatch.delenv(var, raising=False)
        s = Settings(_env_file=None)
        assert s.llm_provider == "openrouter"
        assert s.thinking_level == "max"
        assert s.reasoning_model == "google/gemini-4-neon"
        assert s.image_model == "google/gemini-nano-banana-3"
        assert s.video_model == "google/gemini-omni-1.2-flash"
        assert s.grok_x_search_model == "x-ai/grok-4.7"
        assert s.x_search_backend == "auto"
        assert s.cost_cap_usd == 5.0
        assert s.global_cost_cap_usd == 5.0
        assert not hasattr(s, "publisher_drafts_dir")

    def test_grok_x_search_env_overrides(self, monkeypatch: Any) -> None:
        monkeypatch.setenv("PRED17_GROK_X_SEARCH_MODEL", "x-ai/grok-4.7-beta")
        monkeypatch.setenv("PRED17_X_SEARCH_BACKEND", "grok")
        s = Settings(_env_file=None)
        assert s.grok_x_search_model == "x-ai/grok-4.7-beta"
        assert s.x_search_backend == "grok"

    def test_secrets_excluded_from_repr(self) -> None:
        s = Settings(
            _env_file=None,
            openrouter_api_key="test-secret-key-xyz",  # pragma: allowlist secret
            gemini_api_key="test-gemini-secret-abc",  # pragma: allowlist secret
            hmac_secret="test-hmac-secret",  # noqa: S106  # pragma: allowlist secret
        )
        rendered = repr(s)
        assert "test-secret-key-xyz" not in rendered
        assert "test-gemini-secret-abc" not in rendered
        assert "test-hmac-secret" not in rendered


class TestCliCommands:
    def test_doctor_command_runs_offline(self) -> None:
        runner = CliRunner()
        result = runner.invoke(cli_app, ["doctor"])
        assert result.exit_code == 0, result.output
        json_start = result.output.index("{")
        payload = json.loads(result.output[json_start:])
        assert payload["status"] == "ok"
        assert payload["version"] == "0.2.0"
        assert payload["thinking_level"] == "max"
        assert payload["issues"] == []
        assert payload["models"]["reasoning"] == "google/gemini-4-neon"
        assert payload["models"]["image"] == "google/gemini-nano-banana-3"
        assert payload["models"]["video"] == "google/gemini-omni-1.2-flash"
        assert "gemini_key_configured" in payload
        assert payload["global_cost_cap_usd"] == 5.0

    def test_cli_tool_registry_wires_real_tools(self) -> None:
        from pred17ator.cli import _build_cli_tool_registry
        from pred17ator.llm.gateway import LLMGateway
        from pred17ator.observability.cost import CostTracker

        registry = _build_cli_tool_registry(
            gateway=LLMGateway(),
            tracker=CostTracker(),
            thread_id="t-cli",
            image_model="google/gemini-nano-banana-3",
            video_model="google/gemini-omni-1.2-flash",
        )
        names = {name for name, _ver in registry.list()}  # type: ignore[attr-defined]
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

    def test_status_on_empty_db(self, tmp_path: Path) -> None:
        db = tmp_path / "empty.sqlite"
        runner = CliRunner()
        result = runner.invoke(cli_app, ["status", "--db", str(db)])
        assert result.exit_code == 0, result.output
        assert "No checkpoints found" in result.output

    def test_budget_on_empty_ledger(self, tmp_path: Path) -> None:
        ledger = tmp_path / "ledger.sqlite"
        runner = CliRunner()
        result = runner.invoke(cli_app, ["budget", "--ledger", str(ledger)])
        assert result.exit_code == 0, result.output
        payload = json.loads(result.output)
        assert payload["global_spend_usd"] == 0.0
        assert payload["global_cap_usd"] == 5.0


class TestReplayRunScript:
    def test_replay_missing_db_lists_empty(self, tmp_path: Path) -> None:
        code = replay_main(["--db", str(tmp_path / "missing.sqlite")])
        assert code == 0

    def test_replay_lists_and_inspects_thread(self, tmp_path: Path) -> None:
        from langgraph.graph import END, StateGraph

        db = tmp_path / "replay.sqlite"
        saver = create_sqlite_checkpointer(db)
        try:
            g = StateGraph(GraphState)
            g.add_node("seed", lambda _s: {"user_demand": "X thread test"})
            g.set_entry_point("seed")
            g.add_edge("seed", END)
            compiled = g.compile(checkpointer=saver)
            compiled.invoke(GraphState(), {"configurable": {"thread_id": "thread-replay-1"}})
        finally:
            saver.conn.close()

        assert replay_main(["--db", str(db)]) == 0
        assert replay_main(["--db", str(db), "thread-replay-1"]) == 0
        assert replay_main(["--db", str(db), "nonexistent"]) == 1
