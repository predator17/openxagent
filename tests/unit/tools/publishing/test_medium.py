"""Unit tests for Medium publisher adapter (TASK-024).

Validates:
- TestMediumAdapterProtocol: Tool protocol compliance
- TestMediumAdapterSuccess: successful POST → receipt
- TestMediumAdapterRetry: 5xx retry once → success on second attempt
- TestMediumAdapterRollback: persistent 5xx → rollback to drafts
- TestMediumAdapter4xx: client errors → no retry, immediate rollback
- TestMediumAdapterIdempotency: same key → cached result
- TestMediumAdapterCostTracking: cost_usd and latency_ms

References:
    - Doc #7 ss19.3 (Publisher adapters)
    - TASK-024 acceptance criteria
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path  # noqa: TC003
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from pred17ator.models.base import TraceMetadata
from pred17ator.models.safety import SafetyOutput
from pred17ator.models.tools import (
    PublisherInput,
    Tool,
)
from pred17ator.models.writer import (
    MediumAdaptation,
    WeChatAdaptation,
    WriterOutput,
    XThreadAdaptation,
)
from pred17ator.tools.publishing.medium import MediumPublisher

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_DT = datetime(2026, 5, 18, 12, 0, tzinfo=UTC)
_TRACE = TraceMetadata.unset()


def _medium(**kw: Any) -> MediumAdaptation:
    defaults: dict[str, Any] = {
        "title": "Test Article",
        "subtitle": "Test Subtitle",
        "tags": ["ai"],
    }
    defaults.update(kw)
    return MediumAdaptation(**defaults)


def _wechat(**kw: Any) -> WeChatAdaptation:
    defaults: dict[str, Any] = {
        "title": "Test",
        "summary": "Test summary",
        "wechat_friendly_hooks": ["hook"],
        "censorship_safe": True,
    }
    defaults.update(kw)
    return WeChatAdaptation(**defaults)


def _x_thread(**kw: Any) -> XThreadAdaptation:
    defaults: dict[str, Any] = {
        "thread_posts": ["Test post"],
    }
    defaults.update(kw)
    return XThreadAdaptation(**defaults)


def _draft(**kw: Any) -> WriterOutput:
    defaults: dict[str, Any] = {
        "draft_markdown": "# Test\n\nContent.",
        "medium": _medium(),
        "wechat": _wechat(),
        "x_thread": _x_thread(),
        "confidence_score": 0.9,
        "sources": ["https://example.com"],
        "trace": _TRACE,
    }
    defaults.update(kw)
    return WriterOutput(**defaults)


def _safety(**kw: Any) -> SafetyOutput:
    defaults: dict[str, Any] = {
        "passed": True,
        "risk_score": 0.1,
        "flags": [],
        "wechat_policy_safe": True,
        "recommended_action": "approve",
        "trace": _TRACE,
    }
    defaults.update(kw)
    return SafetyOutput(**defaults)


def _publish_request(**kw: Any) -> Any:
    """Build a PublishRequest for testing."""
    from pred17ator.models.publisher import PublishRequest

    defaults: dict[str, Any] = {
        "platform": "medium",
        "draft": _draft(),
        "visuals": None,
        "safety": _safety(),
        "idempotency_key": "test-thread:publisher.medium:1",
    }
    defaults.update(kw)
    return PublishRequest(**defaults)


def _publisher_input(
    request: Any | None = None,
) -> PublisherInput:
    return PublisherInput(request=request or _publish_request())


def _mock_response(
    status_code: int = 201,
    json_data: dict[str, Any] | None = None,
) -> MagicMock:
    """Build a mock httpx.Response."""
    resp = MagicMock()
    resp.status_code = status_code
    if json_data is None:
        json_data = {
            "data": {
                "id": "abc123",
                "url": "https://medium.com/test-article",
            },
        }
    resp.json.return_value = json_data
    return resp


# ---------------------------------------------------------------------------
# TestMediumAdapterProtocol
# ---------------------------------------------------------------------------


class TestMediumAdapterProtocol:
    """Tool protocol compliance."""

    def test_adapter_has_correct_name(self) -> None:
        adapter = MediumPublisher()
        assert adapter.name == "publisher.medium"

    def test_adapter_has_correct_version(self) -> None:
        adapter = MediumPublisher()
        assert adapter.version == "1.0"

    def test_adapter_is_idempotent(self) -> None:
        adapter = MediumPublisher()
        assert adapter.is_idempotent is True

    def test_adapter_has_idempotency_key_template(self) -> None:
        adapter = MediumPublisher()
        assert "publisher.medium" in adapter.idempotency_key_template

    def test_adapter_satisfies_tool_protocol(self) -> None:
        adapter = MediumPublisher()
        assert isinstance(adapter, Tool)

    @pytest.mark.asyncio
    async def test_adapter_reads_only_draft(
        self,
    ) -> None:
        """Adapter never modifies WriterOutput content."""
        draft = _draft()
        original_md = draft.draft_markdown
        adapter = MediumPublisher()
        payload = _publisher_input(request=_publish_request(draft=draft))
        key = "test-thread:publisher.medium:read-only"

        with patch(
            "pred17ator.tools.publishing.medium._http_post",
        ) as mock_post:
            mock_post.return_value = _mock_response(201)
            await adapter(payload, idempotency_key=key)

        # Draft content must be unchanged after adapter call
        assert draft.draft_markdown == original_md


# ---------------------------------------------------------------------------
# TestMediumAdapterSuccess
# ---------------------------------------------------------------------------


class TestMediumAdapterSuccess:
    """Successful POST to Medium API."""

    @pytest.mark.asyncio
    async def test_medium_adapter_success(
        self,
        tmp_path: Path,
    ) -> None:
        """Mocked httpx POST → 201 → PublishReceipt(status='published')."""
        adapter = MediumPublisher(drafts_dir=tmp_path)
        payload = _publisher_input()
        key = "test-thread:publisher.medium:1"

        with patch(
            "pred17ator.tools.publishing.medium._http_post",
        ) as mock_post:
            mock_post.return_value = _mock_response(201)
            envelope = await adapter(payload, idempotency_key=key)

        assert envelope.ok is True
        assert envelope.value is not None
        assert envelope.value.receipt.status == "published"
        assert envelope.value.receipt.platform == "medium"
        assert envelope.value.receipt.external_id == "abc123"

    @pytest.mark.asyncio
    async def test_medium_adapter_cost_tracking(
        self,
        tmp_path: Path,
    ) -> None:
        """Receipt includes cost_usd and latency_ms."""
        adapter = MediumPublisher(drafts_dir=tmp_path)
        payload = _publisher_input()
        key = "test-thread:publisher.medium:1"

        with patch(
            "pred17ator.tools.publishing.medium._http_post",
        ) as mock_post:
            mock_post.return_value = _mock_response(201)
            envelope = await adapter(payload, idempotency_key=key)

        assert envelope.ok is True
        assert envelope.value is not None
        receipt = envelope.value.receipt
        assert receipt.cost_usd >= 0.0
        assert receipt.latency_ms >= 0


# ---------------------------------------------------------------------------
# TestMediumAdapterRetry
# ---------------------------------------------------------------------------


class TestMediumAdapterRetry:
    """5xx retry once, then success on second attempt."""

    @pytest.mark.asyncio
    async def test_medium_adapter_api_error_retry(
        self,
        tmp_path: Path,
    ) -> None:
        """5xx → retry once → success on second attempt."""
        adapter = MediumPublisher(drafts_dir=tmp_path)
        payload = _publisher_input()
        key = "test-thread:publisher.medium:2"

        with patch(
            "pred17ator.tools.publishing.medium._http_post",
        ) as mock_post:
            # First call: 500, second call: 201
            mock_post.side_effect = [
                _mock_response(500),
                _mock_response(201),
            ]
            envelope = await adapter(payload, idempotency_key=key)

        assert envelope.ok is True
        assert envelope.attempts == 2
        assert mock_post.call_count == 2


# ---------------------------------------------------------------------------
# TestMediumAdapterRollback
# ---------------------------------------------------------------------------


class TestMediumAdapterRollback:
    """Persistent 5xx → rollback to drafts folder."""

    @pytest.mark.asyncio
    async def test_medium_adapter_api_error_rollback(
        self,
        tmp_path: Path,
    ) -> None:
        """5xx → retry → 5xx again → rollback + Drafts folder + error JSON."""
        adapter = MediumPublisher(drafts_dir=tmp_path)
        payload = _publisher_input()
        key = "test-thread:publisher.medium:3"

        with patch(
            "pred17ator.tools.publishing.medium._http_post",
        ) as mock_post:
            mock_post.return_value = _mock_response(503)
            envelope = await adapter(payload, idempotency_key=key)

        assert envelope.ok is False
        assert envelope.error is not None
        assert envelope.attempts == 2

    @pytest.mark.asyncio
    async def test_medium_adapter_drafts_folder_created(
        self,
        tmp_path: Path,
    ) -> None:
        """On failure, drafts/ folder has .md file + _error.json."""
        adapter = MediumPublisher(drafts_dir=tmp_path)
        payload = _publisher_input()
        key = "test-thread:publisher.medium:4"

        with patch(
            "pred17ator.tools.publishing.medium._http_post",
        ) as mock_post:
            mock_post.return_value = _mock_response(503)
            await adapter(payload, idempotency_key=key)

        # Check drafts folder exists
        assert tmp_path.exists()  # noqa: ASYNC240
        md_files = list(tmp_path.glob("*.md"))  # noqa: ASYNC240
        json_files = list(tmp_path.glob("*_error.json"))  # noqa: ASYNC240
        assert len(md_files) >= 1
        assert len(json_files) >= 1


# ---------------------------------------------------------------------------
# TestMediumAdapter4xx
# ---------------------------------------------------------------------------


class TestMediumAdapter4xx:
    """Client errors → no retry, immediate rollback."""

    @pytest.mark.asyncio
    async def test_medium_adapter_4xx_no_retry(
        self,
        tmp_path: Path,
    ) -> None:
        """400/401/403 → no retry, immediate rollback."""
        adapter = MediumPublisher(drafts_dir=tmp_path)
        payload = _publisher_input()
        key = "test-thread:publisher.medium:5"

        with patch(
            "pred17ator.tools.publishing.medium._http_post",
        ) as mock_post:
            mock_post.return_value = _mock_response(401)
            envelope = await adapter(payload, idempotency_key=key)

        assert envelope.ok is False
        assert envelope.attempts == 1
        # Only one call — no retry on 4xx
        assert mock_post.call_count == 1


# ---------------------------------------------------------------------------
# TestMediumAdapterIdempotency
# ---------------------------------------------------------------------------


class TestMediumAdapterIdempotency:
    """Same idempotency_key → cached result, no duplicate POST."""

    @pytest.mark.asyncio
    async def test_medium_adapter_idempotency(
        self,
        tmp_path: Path,
    ) -> None:
        """Same idempotency_key → second call returns cached result."""
        adapter = MediumPublisher(drafts_dir=tmp_path)
        payload = _publisher_input()
        key = "test-thread:publisher.medium:6"

        with patch(
            "pred17ator.tools.publishing.medium._http_post",
        ) as mock_post:
            mock_post.return_value = _mock_response(201)
            result1 = await adapter(payload, idempotency_key=key)
            result2 = await adapter(payload, idempotency_key=key)

        assert result1.ok is True
        assert result2.ok is True
        # Only one HTTP call — second used cache
        assert mock_post.call_count == 1
        # Same receipt
        assert result1.value is not None
        assert result2.value is not None
        assert result1.value.receipt.external_id == result2.value.receipt.external_id


# ---------------------------------------------------------------------------
# TestMediumAdapterErrorCodes — F-07: differentiated error codes
# ---------------------------------------------------------------------------


class TestMediumAdapterErrorCodes:
    """Error codes differentiated by HTTP status and network error."""

    @pytest.mark.asyncio
    async def test_401_produces_auth_failed(
        self,
        tmp_path: Path,
    ) -> None:
        """401 → code=tool.publisher.auth_failed, retryable=False."""
        adapter = MediumPublisher(drafts_dir=tmp_path)
        payload = _publisher_input()
        key = "test-thread:publisher.medium:err-401"

        with patch(
            "pred17ator.tools.publishing.medium._http_post",
        ) as mock_post:
            mock_post.return_value = _mock_response(401)
            envelope = await adapter(payload, idempotency_key=key)

        assert envelope.ok is False
        assert envelope.error is not None
        assert envelope.error.code == "tool.publisher.auth_failed"
        assert envelope.error.retryable is False

    @pytest.mark.asyncio
    async def test_403_produces_auth_failed(
        self,
        tmp_path: Path,
    ) -> None:
        """403 → code=tool.publisher.auth_failed, retryable=False."""
        adapter = MediumPublisher(drafts_dir=tmp_path)
        payload = _publisher_input()
        key = "test-thread:publisher.medium:err-403"

        with patch(
            "pred17ator.tools.publishing.medium._http_post",
        ) as mock_post:
            mock_post.return_value = _mock_response(403)
            envelope = await adapter(payload, idempotency_key=key)

        assert envelope.error is not None
        assert envelope.error.code == "tool.publisher.auth_failed"

    @pytest.mark.asyncio
    async def test_429_produces_rate_limited(
        self,
        tmp_path: Path,
    ) -> None:
        """429 → code=tool.publisher.medium.rate_limited, retryable=True."""
        adapter = MediumPublisher(drafts_dir=tmp_path)
        payload = _publisher_input()
        key = "test-thread:publisher.medium:err-429"

        with patch(
            "pred17ator.tools.publishing.medium._http_post",
        ) as mock_post:
            mock_post.return_value = _mock_response(429)
            envelope = await adapter(payload, idempotency_key=key)

        assert envelope.error is not None
        assert envelope.error.code == "tool.publisher.medium.rate_limited"
        assert envelope.error.retryable is True

    @pytest.mark.asyncio
    async def test_503_produces_server_error(
        self,
        tmp_path: Path,
    ) -> None:
        """503 → code=tool.publisher.medium.server_error, retryable=True."""
        adapter = MediumPublisher(drafts_dir=tmp_path)
        payload = _publisher_input()
        key = "test-thread:publisher.medium:err-503"

        with patch(
            "pred17ator.tools.publishing.medium._http_post",
        ) as mock_post:
            mock_post.return_value = _mock_response(503)
            envelope = await adapter(payload, idempotency_key=key)

        assert envelope.error is not None
        assert envelope.error.code == "tool.publisher.medium.server_error"
        assert envelope.error.retryable is True

    @pytest.mark.asyncio
    async def test_400_produces_unknown(
        self,
        tmp_path: Path,
    ) -> None:
        """400 → code=tool.publisher.medium.unknown, retryable=False."""
        adapter = MediumPublisher(drafts_dir=tmp_path)
        payload = _publisher_input()
        key = "test-thread:publisher.medium:err-400"

        with patch(
            "pred17ator.tools.publishing.medium._http_post",
        ) as mock_post:
            mock_post.return_value = _mock_response(400)
            envelope = await adapter(payload, idempotency_key=key)

        assert envelope.error is not None
        assert envelope.error.code == "tool.publisher.medium.unknown"
        assert envelope.error.retryable is False


# ---------------------------------------------------------------------------
# TestMediumAdapterNetworkError — F-08: network exception handling
# ---------------------------------------------------------------------------


class TestMediumAdapterNetworkError:
    """Network exceptions produce appropriate error messages."""

    @pytest.mark.asyncio
    async def test_network_exception_produces_network_error(
        self,
        tmp_path: Path,
    ) -> None:
        """Network exception → code=tool.publisher.network_error."""
        adapter = MediumPublisher(drafts_dir=tmp_path)
        payload = _publisher_input()
        key = "test-thread:publisher.medium:net-err"

        with patch(
            "pred17ator.tools.publishing.medium._http_post",
        ) as mock_post:
            mock_post.side_effect = ConnectionError("DNS resolution failed")
            envelope = await adapter(payload, idempotency_key=key)

        assert envelope.ok is False
        assert envelope.error is not None
        assert envelope.error.code == "tool.publisher.network_error"
        assert "network error" in envelope.error.message.lower()
        assert "DNS resolution failed" in envelope.error.message
        assert envelope.error.retryable is True

    @pytest.mark.asyncio
    async def test_network_exception_no_misleading_status(
        self,
        tmp_path: Path,
    ) -> None:
        """Network error message must NOT say 'returned 0'."""
        adapter = MediumPublisher(drafts_dir=tmp_path)
        payload = _publisher_input()
        key = "test-thread:publisher.medium:net-err2"

        with patch(
            "pred17ator.tools.publishing.medium._http_post",
        ) as mock_post:
            mock_post.side_effect = OSError("Connection refused")
            envelope = await adapter(payload, idempotency_key=key)

        assert envelope.ok is False
        assert envelope.error is not None
        assert "returned 0" not in envelope.error.message
