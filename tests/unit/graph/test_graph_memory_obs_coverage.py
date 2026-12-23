"""Comprehensive coverage tests for graph checkpointers, interrupts, memory, and observability.

Covers:
    - ``graph/postgres_checkpointer.py``: sync & async factories (SQLite default,
      Postgres missing DSN, Postgres ImportError, mocked ``psycopg`` /
      ``AsyncPostgresSaver`` happy paths).
    - ``graph/checkpointer.py``: ``create_checkpointer`` / ``create_async_checkpointer``
      for SQLite and Postgres, ``list_checkpoint_threads`` & ``alist_checkpoint_threads``
      for ``:memory:``, missing DB, and DB without ``checkpoints`` table.
    - ``graph/interrupts.py``: ``topic_checkpoint`` (dict, int, fallback, empty
      alternatives, ``custom_title`` / ``custom_angle``) and ``human_checkpoint``
      (dict resume, bad-type resume, notification dispatch warning, whitespace edit).
    - ``memory/_llm_moderation.py``: language override, ``models_config`` entry,
      prompt metadata error fallback, missing prompt_loader, invalid JSON, dict content.
    - ``memory/_embedding.py``: cached ``SentenceTransformer`` singleton via env toggle.
    - ``memory/pii_rules.py``: invalid YAML root, unknown token/post_check, fallback.
    - ``observability/langfuse_exporter.py``: v3 ``start_observation`` + ``.end()``,
      ``flush()`` / ``shutdown()``, trace creation error, and tuple PII scrubbing.
"""

from __future__ import annotations

from datetime import UTC, datetime
import sqlite3
import sys
from types import ModuleType, SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from openxagent.config.models import CheckpointerConfig, ModelRoutingEntry, ModelsConfig
from openxagent.graph import (
    checkpointer as cp_mod,
    interrupts as intr_mod,
    postgres_checkpointer as pg_mod,
)
from openxagent.memory import _embedding as emb_mod, pii_rules
from openxagent.memory._llm_moderation import LLMModerationPass
from openxagent.models.base import Citation, TraceMetadata
from openxagent.models.scout import TopicProposal
from openxagent.observability import langfuse_exporter as lf_mod

if TYPE_CHECKING:
    from pathlib import Path


# ---------------------------------------------------------------------------
# graph/postgres_checkpointer.py & graph/checkpointer.py
# ---------------------------------------------------------------------------


class TestCheckpointersCoverage:
    """Cover sync/async Postgres & SQLite checkpointer factories and thread listing."""

    @pytest.mark.asyncio
    async def test_postgres_checkpointer_sync_and_async_paths(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        db_file = tmp_path / "async_prod.sqlite"
        monkeypatch.setenv("OPENXAGENT_CHECKPOINTER__BACKEND", "sqlite")
        monkeypatch.delenv("OPENXAGENT_CHECKPOINTER__POSTGRES_DSN", raising=False)
        monkeypatch.setenv("OPENXAGENT_CHECKPOINTER__SQLITE_PATH", str(db_file))

        saver = await pg_mod.create_async_prod_checkpointer()
        await saver.conn.close()  # type: ignore[attr-defined]

        # Postgres backend without DSN raises ValueError
        monkeypatch.setenv("OPENXAGENT_CHECKPOINTER__BACKEND", "postgres")
        with pytest.raises(ValueError, match="no DSN provided"):
            await pg_mod.create_async_prod_checkpointer()

        # Missing optional postgres package raises clear ImportError
        with patch.dict(sys.modules, {"psycopg": None, "langgraph.checkpoint.postgres.aio": None}):
            with pytest.raises(ImportError, match="langgraph-checkpoint-postgres"):
                await pg_mod.create_async_postgres_saver("postgresql://localhost/db")

        # Mocked psycopg + PostgresSaver / AsyncPostgresSaver happy paths
        sync_saver = MagicMock()
        async_saver = MagicMock()
        async_saver.setup = AsyncMock()

        fake_psycopg = ModuleType("psycopg")
        fake_psycopg.connect = MagicMock(return_value="sync-conn")  # type: ignore[attr-defined]
        fake_psycopg.AsyncConnection = SimpleNamespace(  # type: ignore[attr-defined]
            connect=AsyncMock(return_value="async-conn")
        )
        fake_pg_mod = ModuleType("langgraph.checkpoint.postgres")
        fake_pg_mod.PostgresSaver = MagicMock(return_value=sync_saver)  # type: ignore[attr-defined]
        fake_pg_aio = ModuleType("langgraph.checkpoint.postgres.aio")
        fake_pg_aio.AsyncPostgresSaver = MagicMock(return_value=async_saver)  # type: ignore[attr-defined]

        with patch.dict(
            sys.modules,
            {
                "psycopg": fake_psycopg,
                "langgraph.checkpoint.postgres": fake_pg_mod,
                "langgraph.checkpoint.postgres.aio": fake_pg_aio,
            },
        ):
            assert pg_mod._create_postgres_saver("postgresql://u@h/db") is sync_saver
            sync_saver.setup.assert_called_once()
            got_async = await pg_mod.create_async_prod_checkpointer("postgresql://u@h/db")
            assert got_async is async_saver
            async_saver.setup.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_checkpointer_listing_and_config_factories(self, tmp_path: Path) -> None:
        # :memory: and empty SQLite DB without checkpoints table return []
        assert cp_mod.list_checkpoint_threads(":memory:") == []
        assert await cp_mod.alist_checkpoint_threads(":memory:") == []

        empty_db = tmp_path / "empty.sqlite"
        conn = sqlite3.connect(empty_db)
        conn.execute("CREATE TABLE other (id INT)")
        conn.commit()
        conn.close()

        assert cp_mod.list_checkpoint_threads(empty_db) == []
        assert await cp_mod.alist_checkpoint_threads(empty_db) == []

        # Config factories: missing DSN error + async sqlite happy path
        pg_no_dsn = CheckpointerConfig(backend="postgres", postgres_dsn=None)
        with pytest.raises(ValueError, match="no postgres_dsn"):
            cp_mod.create_checkpointer(pg_no_dsn)
        with pytest.raises(ValueError, match="no postgres_dsn"):
            await cp_mod.create_async_checkpointer(pg_no_dsn)

        sqlite_cfg = CheckpointerConfig(
            backend="sqlite", sqlite_path=str(tmp_path / "cfg_async.sqlite")
        )
        async_cp = await cp_mod.create_async_checkpointer(sqlite_cfg)
        await async_cp.conn.close()  # type: ignore[attr-defined]

        pg_cfg = CheckpointerConfig(backend="postgres", postgres_dsn="postgresql://h/db")
        mock_pg = MagicMock()
        with patch(
            "openxagent.graph.postgres_checkpointer.create_async_postgres_saver",
            AsyncMock(return_value=mock_pg),
        ):
            assert await cp_mod.create_async_checkpointer(pg_cfg) is mock_pg


# ---------------------------------------------------------------------------
# graph/interrupts.py
# ---------------------------------------------------------------------------


class TestInterruptsCoverage:
    """Cover ``topic_checkpoint`` & ``human_checkpoint`` resume payload and error branches."""

    @pytest.mark.asyncio
    async def test_topic_checkpoint_resume_variants(self) -> None:
        prop = TopicProposal(
            title="Original Title",
            angle="Original Angle",
            rationale="Solid",
            virality_score=0.9,
            mood_alignment=0.8,
            projected_engagement=12000.0,
            citations=[Citation(url="https://x.com/i/status/3", title="Ref")],
            trace=TraceMetadata.unset(),
        )

        # Empty alternatives fallback
        with patch.object(intr_mod, "interrupt", return_value="unexpected"):
            res_empty = await intr_mod.topic_checkpoint({})
        assert res_empty == {"selected_topic_index": 0, "topic_confirmed": True}

        # Dict resume with custom_title and custom_angle + fallback to current topic_proposal
        with patch.object(
            intr_mod,
            "interrupt",
            return_value={
                "selected_index": 0,
                "custom_title": "Custom Title",
                "custom_angle": "Custom Angle",
            },
        ):
            res_custom = await intr_mod.topic_checkpoint({"topic_proposal": prop})
        assert res_custom["topic_proposal"].title == "Custom Title"
        assert res_custom["topic_proposal"].angle == "Custom Angle"

        # Int resume
        with patch.object(intr_mod, "interrupt", return_value=0):
            res_int = await intr_mod.topic_checkpoint({"topic_alternatives": [prop]})
        assert res_int["selected_topic_index"] == 0

    @pytest.mark.asyncio
    async def test_human_checkpoint_dict_bad_type_and_dispatch_failure(self) -> None:
        bad_registry = MagicMock()
        bad_registry.dispatch = AsyncMock(return_value=SimpleNamespace(ok=False))

        # Dict resume rejecting with feedback + direct _process_decision without feedback
        now = datetime.now(UTC)
        with patch.object(
            intr_mod,
            "interrupt",
            return_value={
                "approved": False,
                "hmac_token": "unused",
                "feedback": {
                    "free_text": "Rejected",
                    "sentiment": "reject",
                    "received_at": now.isoformat(),
                },
            },
        ):
            res = await intr_mod.human_checkpoint(
                {},
                channel_registry=bad_registry,
                now_fn=lambda: now,
            )
        assert res["human_approved"] is False
        assert res["feedback_history"][0].free_text == "Rejected"

        # Default reject feedback branch in _process_decision when feedback is None
        from openxagent.models.user import HumanCheckpointDecision

        default_rej = intr_mod._process_decision(
            HumanCheckpointDecision.model_construct(
                approved=False,
                feedback=None,
                auto_paused=False,
                hmac_token="unit-hmac",  # noqa: S106
                edited_posts=None,
            ),
            now,
        )
        assert default_rej["feedback_history"][0].free_text == "Rejected"

        # Invalid resume payload type raises TypeError
        with (
            patch.object(intr_mod, "interrupt", return_value=12345),
            pytest.raises(TypeError, match="Unexpected human_checkpoint resume payload"),
        ):
            await intr_mod.human_checkpoint({})

        # _apply_edited_posts with whitespace-only list returns None
        assert intr_mod._apply_edited_posts(None, ["   "]) is None


# ---------------------------------------------------------------------------
# memory/_llm_moderation.py, memory/_embedding.py, memory/pii_rules.py
# ---------------------------------------------------------------------------


class TestMemoryModulesCoverage:
    """Cover LLM moderation, sentence-transformers singleton, and PII rules validation."""

    @pytest.mark.asyncio
    async def test_llm_moderation_pass_branches(self) -> None:
        entry = ModelRoutingEntry(
            model="google/gemini-4-neon",
            temperature=0.1,
            max_tokens=512,
            timeout_seconds=30,
        )
        models_cfg = ModelsConfig(defaults=entry, agents={"memory_pii": entry})
        loader = MagicMock()
        loader.render.return_value = SimpleNamespace(
            messages=[SimpleNamespace(role="user", content="redact me")]
        )
        gw = MagicMock()

        # prompt_loader is None -> returns original text unchanged
        no_loader = LLMModerationPass(gateway=gw, prompt_loader=None)
        assert await no_loader.redact("hello", context={"language": "zh"}) == "hello"

        # Invalid JSON string -> returns original text
        gw.complete = AsyncMock(return_value=SimpleNamespace(content="{bad json"))
        mod = LLMModerationPass(gateway=gw, prompt_loader=loader, models_config=models_cfg)
        assert await mod.redact("alice@example.com", context={"language": "en"}) == (
            "alice@example.com"
        )

        # Non-dict JSON array -> returns original text
        gw.complete = AsyncMock(return_value=SimpleNamespace(content='["array"]'))
        assert await mod.redact("raw") == "raw"

        # Dict response content -> extracts redacted text
        gw.complete = AsyncMock(return_value=SimpleNamespace(content={"text": "[EMAIL]"}))
        assert await mod.redact("alice@example.com") == "[EMAIL]"

        # Non-str/non-dict response -> returns original text
        gw.complete = AsyncMock(return_value=SimpleNamespace(content=999))
        assert await mod.redact("keep") == "keep"

        # _resolve_model_id fallback when loader.load raises
        loader.load.side_effect = RuntimeError("missing")
        mod_no_cfg = LLMModerationPass(gateway=gw, prompt_loader=loader)
        assert mod_no_cfg._resolve_model_id() == "google/gemini-4-neon"

    def test_embedding_sentence_transformers_singleton(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class _FakeArray:
            def tolist(self) -> list[list[float]]:
                return [[0.5] * emb_mod.EMBEDDING_DIMENSION]

        fake_model = MagicMock()
        fake_model.encode.return_value = _FakeArray()
        fake_st_cls = MagicMock(return_value=fake_model)
        fake_st_mod = ModuleType("sentence_transformers")
        fake_st_mod.SentenceTransformer = fake_st_cls  # type: ignore[attr-defined]

        monkeypatch.setattr(emb_mod, "_ST_MODEL", None)
        monkeypatch.setenv("OPENXAGENT_MEMORY_EMBEDDING", "sentence_transformers")
        with patch.dict(sys.modules, {"sentence_transformers": fake_st_mod}):
            vecs = emb_mod.default_embedding_fn(["hello world"])
            # Second call reuses cached singleton
            vecs2 = emb_mod.default_embedding_fn(["hello again"])
        assert len(vecs[0]) == emb_mod.EMBEDDING_DIMENSION
        assert len(vecs2[0]) == emb_mod.EMBEDDING_DIMENSION
        fake_st_cls.assert_called_once_with("all-MiniLM-L6-v2")

    def test_pii_rules_validation_errors_and_fallback(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        bad_root = tmp_path / "root.yaml"
        bad_root.write_text("- not-a-mapping\n", encoding="utf-8")
        monkeypatch.setattr(pii_rules, "_CONFIG_PATH", bad_root)
        with pytest.raises(TypeError, match="must be a mapping"):
            pii_rules._load_rules_from_config()

        bad_token = tmp_path / "tok.yaml"
        bad_token.write_text(
            "regex_rules:\n  - id: r1\n    token: NO_SUCH_TOKEN\n    pattern: 'abc'\n",
            encoding="utf-8",
        )
        monkeypatch.setattr(pii_rules, "_CONFIG_PATH", bad_token)
        with pytest.raises(ValueError, match="Unknown token key"):
            pii_rules._load_rules_from_config()

        bad_check = tmp_path / "chk.yaml"
        bad_check.write_text(
            "regex_rules:\n  - id: r2\n    token: email\n    pattern: 'abc'\n"
            "    post_check: magic_check\n",
            encoding="utf-8",
        )
        monkeypatch.setattr(pii_rules, "_CONFIG_PATH", bad_check)
        with pytest.raises(ValueError, match="Unknown post_check"):
            pii_rules._load_rules_from_config()

        # get_rules() falls back cleanly when config is missing
        monkeypatch.setattr(pii_rules, "_CONFIG_PATH", tmp_path / "missing.yaml")
        assert len(pii_rules.get_rules()) >= 5


# ---------------------------------------------------------------------------
# observability/langfuse_exporter.py
# ---------------------------------------------------------------------------


class TestLangfuseExporterCoverage:
    """Cover v3 ``start_observation``, ``flush``, ``shutdown``, and tuple PII scrubbing."""

    def test_v3_start_observation_flush_shutdown_and_tuple_scrubbing(self) -> None:
        exporter = lf_mod.LangfuseExporter()

        obs = MagicMock()
        v3_client = SimpleNamespace(
            start_observation=MagicMock(return_value=obs),
            flush=MagicMock(),
            shutdown=MagicMock(),
        )
        exporter._client = v3_client

        with exporter.trace(
            "writer",
            thread_id="t-lf-1",
            level="ERROR",
            tags={"contact": ("alice@example.com", "clean")},
        ) as span:
            assert span is obs

        obs.end.assert_called_once()
        sent_meta = v3_client.start_observation.call_args.kwargs["metadata"]
        assert isinstance(sent_meta["contact"], tuple)
        assert "alice@example.com" not in sent_meta["contact"][0]

        exporter.flush()
        exporter.shutdown()
        v3_client.flush.assert_called_once()
        v3_client.shutdown.assert_called_once()

        # Trace creation failure yields None without raising
        v3_client.start_observation.side_effect = RuntimeError("lf down")
        with exporter.trace("writer", thread_id="t-lf-2", level="ERROR") as span_none:
            assert span_none is None
