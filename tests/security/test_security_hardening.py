"""Comprehensive security & packaging hardening tests (Wave 2).

Covers:
    - H-1: HMAC fail-closed in prod, ephemeral dev secret, decision & thread binding,
           safe GET confirmation form vs POST mutation.
    - H-2: CSWSH WebSocket Origin rejection (1008), cross-site CSRF Origin/Sec-Fetch-Site
           blocks, baseline security headers (preserving SVG sandbox CSP), optional
           OPENXAGENT_STUDIO_API_TOKEN Bearer/WS auth, non-loopback CLI serve guard,
           and unified 127.0.0.1 base_url default.
    - H-3: SSRF egress URL validation (HTTPS-only, credentials, loopback/metadata/RFC1918/
           ULA/multicast/unspecified/DNS rebinding/gaierror) & local reference_image_uris
           confinement in OpenRouter and Gemini image adapters.
    - H-4: AST-safe boolean rule engine rejecting code-injection payloads with ValueError.
    - H-5: Verified SSLContext on SMTP_SSL and STARTTLS.
    - M-1: Media extension allowlist, Cache-Control: private, no-store, defusedxml SVG
           allowlist sanitizer.
    - M-2: Backup tar decompression-bomb cap, symlink/entry checks, and JSON schema check.
    - M-3: Strict msgpack serde passed to PostgresSaver and AsyncPostgresSaver.
    - M-4: follow_redirects=False in ModelCatalogService httpx clients.
    - L-2: Expanded PIIScrubber & pii-rules-v1.0.yaml secret patterns.
    - L-3: PRAGMA journal_mode=MEMORY on x_tokens.sqlite & sanitized error responses.
    - Packaging: PEP 561 py.typed & _paths.py wheel-bundle fallback.
"""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path
import socket
import ssl
import sys
import tarfile
from types import ModuleType
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient
import httpx
import jsonschema
from PIL import Image
import pytest
from starlette.websockets import WebSocketDisconnect
from typer.testing import CliRunner

from openxagent import _paths, cli
from openxagent.agents._rule_engine import (
    _RuleEngine,
    compile_rule_condition,
    evaluate_rule_condition,
)
from openxagent.llm.catalog import ModelCatalogService
from openxagent.memory.backup import restore_snapshot
from openxagent.memory.pii import RegexPass
from openxagent.observability.redaction import PIIScrubber
from openxagent.settings import Settings, get_settings
from openxagent.tools._url_safety import resolve_safe_local_reference, validate_egress_url
from openxagent.tools.images.gemini_image import GeminiImageAdapter
from openxagent.tools.images.llm_image_gen import sanitize_svg
from openxagent.tools.images.openrouter_image import OpenRouterImageAdapter
from openxagent.tools.notifications import (
    EmailAdapter,
    NotificationPayload,
    _get_hmac_secret,
    generate_hmac_token,
    verify_hmac_token,
)
from openxagent.tools.publishing.x_oauth import XTokenStore
from openxagent.tools.videos.gemini_video import GeminiVideoAdapter
from openxagent.tools.videos.openrouter_video import OpenRouterVideoAdapter
from openxagent.web.app import create_app
from openxagent.web.manager import CampaignManager
from openxagent.web.schemas import (
    CampaignDetail,
    InterruptDetail,
    SafetyDetail,
    XThreadDetail,
    utc_now_iso,
)


def _png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (16, 16), (10, 20, 30)).save(buf, format="PNG")
    return buf.getvalue()


def _seed_review_campaign(manager: CampaignManager, thread_id: str) -> str:
    ikey = f"{thread_id}:human:0"
    now = utc_now_iso()
    camp = CampaignDetail(
        thread_id=thread_id,
        demand="Security test campaign",
        status="awaiting_review",
        created_at=now,
        updated_at=now,
        x_thread=XThreadDetail(posts=["Safe post #AI"], hashtags=["#AI"]),
        safety=SafetyDetail(passed=True, risk_score=0.05, recommended_action="approve", flags=[]),
        interrupt=InterruptDetail(kind="human_review", idempotency_key=ikey),
    )
    manager._campaigns[thread_id] = camp
    return ikey


def _offline_manager(tmp_path: Path) -> CampaignManager:
    drafts = tmp_path / "drafts"
    (drafts / "images").mkdir(parents=True, exist_ok=True)
    (drafts / "videos").mkdir(parents=True, exist_ok=True)
    return CampaignManager(
        campaigns_db_path=tmp_path / "campaigns.sqlite",
        checkpoints_db_path=tmp_path / "checkpoints.sqlite",
        cost_ledger_db_path=tmp_path / "cost_ledger.sqlite",
        drafts_dir=drafts,
        x_token_store_path=tmp_path / "x_tokens.sqlite",
        env_status_fn=lambda: (True, True, False),
    )


# ---------------------------------------------------------------------------
# H-4: AST-Safe Boolean Rule Engine
# ---------------------------------------------------------------------------


class TestAstRuleEngineHardening:
    """Verify AST-only rule engine rejects code injection and supports valid expressions."""

    @pytest.mark.parametrize(
        "malicious",
        [
            "().__class__.__base__.__subclasses__()",
            "__import__('os').system('id')",
            "open('/etc/passwd').read()",
            "eval('1+1')",
            "getattr(has_draft, '__class__')",
            "state['secret']",
            "[x for x in (1, 2)]",
            "lambda x: x",
            "__dunder__ == true",
            "_private_var == true",
            "1 + 2 == 3",
        ],
    )
    def test_rejects_injection_payloads(self, malicious: str) -> None:
        with pytest.raises(ValueError):
            compile_rule_condition(malicious)

    def test_evaluates_allowlisted_boolean_comparisons_and_containers(self) -> None:
        expr = compile_rule_condition(
            "not published and score >= -1 and last_node in ('critic', 'safety') "
            "and flag is not none"
        )
        assert (
            evaluate_rule_condition(
                expr,
                {"published": False, "score": 88, "last_node": "critic", "flag": True},
            )
            is True
        )
        assert (
            evaluate_rule_condition(
                expr,
                {"published": True, "score": 88, "last_node": "critic", "flag": True},
            )
            is False
        )

    def test_rule_engine_rejects_malicious_yaml_at_load_time(self, tmp_path: Path) -> None:
        bad_yaml = tmp_path / "routing-evil.yaml"
        bad_yaml.write_text(
            "rules:\n"
            "  - condition: '().__class__.__base__.__subclasses__()'\n"
            "    next_node: end\n"
            "    priority: 100\n"
            "default_node: scout\n",
            encoding="utf-8",
        )
        with pytest.raises(ValueError):
            _RuleEngine(bad_yaml)


# ---------------------------------------------------------------------------
# H-3: SSRF URL Validation & Local Reference Confinement
# ---------------------------------------------------------------------------


class TestUrlSafetyAndLocalConfinement:
    """Verify SSRF egress guard and local reference_image_uris path confinement."""

    @pytest.mark.parametrize(
        "bad_url",
        [
            "",
            "   ",
            "http://cdn.example.com/a.png",
            "file:///etc/passwd",
            "ftp://cdn.example.com/a.png",
            "https://user:pass@cdn.example.com/a.png",  # pragma: allowlist secret
            "https://127.0.0.1/secret.png",
            "https://127.1.2.3/secret.png",
            "https://[::1]/secret.png",
            "https://[::ffff:127.0.0.1]/secret.png",
            "https://169.254.169.254/latest/meta-data/",
            "https://10.0.0.1/internal.png",
            "https://172.16.5.4/internal.png",
            "https://192.168.1.50/internal.png",
            "https://[fc00::1]/ula.png",
            "https://[fe80::1]/linklocal.png",
            "https://0.0.0.0/unspec.png",
            "https://224.0.0.1/multicast.png",
            "https://localhost/admin",
            "https://sub.localhost/admin",
            "https://metadata.google.internal/computeMetadata/v1/",
            "https://cdn.example.com/a.png\r\nX-Injected: 1",
        ],
    )
    def test_validate_egress_url_blocks_ssrf_targets(self, bad_url: str) -> None:
        with pytest.raises(ValueError):
            validate_egress_url(bad_url)

    def test_validate_egress_url_blocks_dns_resolving_to_private_or_metadata_ip(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "openxagent.tools._url_safety.socket.getaddrinfo",
            lambda *_a, **_kw: [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 443))
            ],
        )
        with pytest.raises(ValueError, match="non-public IP"):
            validate_egress_url("https://rebind.example.com/media.mp4")

    def test_validate_egress_url_fails_closed_on_dns_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def _fail_dns(*_a: Any, **_kw: Any) -> Any:
            raise socket.gaierror("Name or service not known")

        monkeypatch.setattr("openxagent.tools._url_safety.socket.getaddrinfo", _fail_dns)
        with pytest.raises(ValueError, match="failed DNS resolution"):
            validate_egress_url("https://unresolvable.example.invalid/media.png")

    def test_validate_egress_url_allows_public_https(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "openxagent.tools._url_safety.socket.getaddrinfo",
            lambda *_a, **_kw: [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
            ],
        )
        assert (
            validate_egress_url("https://cdn.example.com/render.mp4")
            == "https://cdn.example.com/render.mp4"
        )

    @pytest.mark.asyncio
    async def test_media_adapters_reject_ssrf_download_urls(self, tmp_path: Path) -> None:
        ssrf_url = "https://169.254.169.254/latest/meta-data/iam"
        download_attempted = False

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal download_attempted
            if request.method == "POST":
                if request.url.path.endswith("/images"):
                    return httpx.Response(200, json={"data": [{"url": ssrf_url}]})
                if request.url.path.endswith("/videos"):
                    return httpx.Response(
                        200,
                        json={"id": "v1", "status": "completed", "unsigned_urls": [ssrf_url]},
                    )
                return httpx.Response(
                    200,
                    json={
                        "id": "int1",
                        "status": "completed",
                        "outputs": [{"type": "video", "mime_type": "video/mp4", "uri": ssrf_url}],
                    },
                )
            download_attempted = True
            return httpx.Response(200, content=b"leaked")

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            img = OpenRouterImageAdapter(
                api_key="sk-or-test",  # pragma: allowlist secret
                output_dir=tmp_path / "images",
                client=client,
            )
            with pytest.raises(ValueError, match="not globally routable"):
                await img.generate_image("ssrf image")

            or_vid = OpenRouterVideoAdapter(
                api_key="sk-or-test",  # pragma: allowlist secret
                output_dir=tmp_path / "videos",
                client=client,
            )
            with pytest.raises(ValueError, match="not globally routable"):
                await or_vid.generate_video("ssrf video")

            gem_vid = GeminiVideoAdapter(
                api_key="gem-key",  # pragma: allowlist secret
                output_dir=tmp_path / "videos",
                client=client,
            )
            with pytest.raises(ValueError, match="not globally routable"):
                await gem_vid.generate_video("ssrf gemini video")

        assert download_attempted is False

    @pytest.mark.asyncio
    async def test_reference_image_uris_confined_to_allowed_dir(self, tmp_path: Path) -> None:
        drafts_dir = tmp_path / "drafts"
        images_dir = drafts_dir / "images"
        images_dir.mkdir(parents=True)
        outside = tmp_path / "secret.png"
        outside.write_bytes(_png_bytes())
        symlink_escape = drafts_dir / "escape.png"
        symlink_escape.symlink_to(outside)

        # Direct helper checks
        with pytest.raises(ValueError, match="escapes allowed directory"):
            resolve_safe_local_reference("/etc/passwd", drafts_dir)
        with pytest.raises(ValueError, match="escapes allowed directory"):
            resolve_safe_local_reference(str(drafts_dir / ".." / "secret.png"), drafts_dir)
        with pytest.raises(ValueError, match="escapes allowed directory"):
            resolve_safe_local_reference(f"file://{symlink_escape}", drafts_dir)

        b64_png = base64.b64encode(_png_bytes()).decode("ascii")
        called = False

        def handler(_req: httpx.Request) -> httpx.Response:
            nonlocal called
            called = True
            return httpx.Response(200, json={"data": [{"b64_json": b64_png}]})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            or_img = OpenRouterImageAdapter(
                api_key="sk-or-test",  # pragma: allowlist secret
                output_dir=images_dir,
                client=client,
            )
            with pytest.raises(ValueError, match="escapes allowed directory"):
                await or_img.generate_image("leak", reference_image_uris=[f"file://{outside}"])

            gem_img = GeminiImageAdapter(
                api_key="gem-test",  # pragma: allowlist secret
                output_dir=images_dir,
                client=client,
            )
            with pytest.raises(ValueError, match="escapes allowed directory"):
                await gem_img.generate_image(
                    "leak", reference_image_uris=[f"file://{symlink_escape}"]
                )

        assert called is False


# ---------------------------------------------------------------------------
# H-1: HMAC Hardening (Fail-Closed Prod, Decision Binding, GET Confirm vs POST)
# ---------------------------------------------------------------------------


class TestHmacHardening:
    """Verify HMAC fail-closed behavior and decision+thread binding."""

    def test_prod_staging_fail_closed_when_secret_unset(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("OPENXAGENT_HMAC_SECRET", raising=False)
        for env_name in ("production", "prod", "staging"):
            monkeypatch.setenv("OPENXAGENT_ENV", env_name)
            with pytest.raises(RuntimeError, match="OPENXAGENT_HMAC_SECRET"):
                _get_hmac_secret()

    def test_decision_and_thread_binding_prevents_replay(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OPENXAGENT_HMAC_SECRET", "unit-test-hmac-secret-0123456789abcdef")
        approve_tok = generate_hmac_token("k:1", thread_id="camp-A", decision="approve")
        reject_tok = generate_hmac_token("k:1", thread_id="camp-A", decision="reject")
        other_thread_tok = generate_hmac_token("k:1", thread_id="camp-B", decision="approve")

        assert approve_tok != reject_tok
        assert approve_tok != other_thread_tok
        assert verify_hmac_token("k:1", approve_tok, thread_id="camp-A", decision="approve") is True
        assert verify_hmac_token("k:1", reject_tok, thread_id="camp-A", decision="approve") is False
        assert (
            verify_hmac_token("k:1", other_thread_tok, thread_id="camp-A", decision="approve")
            is False
        )

    def test_get_confirmation_form_escapes_html_and_does_not_mutate(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OPENXAGENT_HMAC_SECRET", "unit-test-hmac-secret-0123456789abcdef")
        mgr = _offline_manager(tmp_path)
        tid = "camp_safe_1"
        ikey = _seed_review_campaign(mgr, tid)
        tok = generate_hmac_token(ikey, thread_id=tid, decision="approve")

        with TestClient(create_app(manager=mgr)) as client:
            resp = client.get(
                f"/api/campaigns/{tid}/approve",
                params={"key": ikey, "token": tok},
            )
            assert resp.status_code == 200
            assert "text/html" in resp.headers["content-type"]
            assert resp.headers["cache-control"] == "private, no-store"
            assert '<form method="post"' in resp.text
            assert "<script" not in resp.text.lower()
            # Prefetch GET must NOT mutate state
            assert mgr._campaigns[tid].status == "awaiting_review"


# ---------------------------------------------------------------------------
# H-2 & M-1: CSWSH, CSRF, Security Headers, API Token Auth, Media Allowlist, CLI
# ---------------------------------------------------------------------------


class TestWebSecurityHeadersCsrfCswshAndAuth:
    """Verify HTTP/WS hardening middleware, media restrictions, and CLI LAN guard."""

    def test_security_headers_present_and_svg_sandbox_preserved(self, tmp_path: Path) -> None:
        mgr = _offline_manager(tmp_path)
        (mgr.drafts_dir / "images" / "art.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg"><circle r="5"/></svg>',
            encoding="utf-8",
        )
        (mgr.drafts_dir / "images" / "bad.html").write_text("<h1>xss</h1>", encoding="utf-8")

        with TestClient(create_app(manager=mgr)) as client:
            health = client.get("/api/health")
            assert health.status_code == 200
            assert health.headers["x-frame-options"] == "DENY"
            assert health.headers["x-content-type-options"] == "nosniff"
            assert health.headers["referrer-policy"] == "no-referrer"
            assert "frame-ancestors 'none'" in health.headers["content-security-policy"]
            assert "default-src 'self'" in health.headers["content-security-policy"]

            # SVG retains stricter Content-Security-Policy: sandbox + private, no-store
            svg = client.get("/api/media/images/art.svg")
            assert svg.status_code == 200
            assert svg.headers["content-security-policy"] == "sandbox"
            assert svg.headers["cache-control"] == "private, no-store"
            assert svg.headers["x-frame-options"] == "DENY"

            # Disallowed media extension (.html) is blocked
            html_media = client.get("/api/media/images/bad.html")
            assert html_media.status_code == 400
            assert "Unsupported media file extension" in html_media.json()["detail"]

    def test_csrf_cross_origin_mutating_and_oauth_start_blocked(self, tmp_path: Path) -> None:
        mgr = _offline_manager(tmp_path)
        with TestClient(create_app(manager=mgr)) as client:
            bad_post = client.post(
                "/api/campaigns",
                json={"demand": "csrf attempt"},
                headers={"Origin": "https://evil.example"},
            )
            assert bad_post.status_code == 403

            bad_patch = client.patch(
                "/api/budget/cap",
                json={"global_cap_usd": 10.0},
                headers={"Origin": "https://evil.example"},
            )
            assert bad_patch.status_code == 403

            bad_delete = client.delete(
                "/api/campaigns/anything",
                headers={"Origin": "https://evil.example"},
            )
            assert bad_delete.status_code == 403

            bad_oauth_origin = client.get(
                "/api/x/oauth/start",
                headers={"Origin": "https://evil.example"},
            )
            assert bad_oauth_origin.status_code == 403

            bad_oauth_site = client.get(
                "/api/x/oauth/start",
                headers={"Sec-Fetch-Site": "cross-site"},
            )
            assert bad_oauth_site.status_code == 403

            # Allowed origin succeeds on budget cap update
            good_patch = client.patch(
                "/api/budget/cap",
                json={"global_cap_usd": 6.0},
                headers={"Origin": "http://127.0.0.1:8000"},
            )
            assert good_patch.status_code == 200

            # Same-origin custom port (e.g. --port 9001 or Playwright ephemeral port) succeeds
            same_origin_patch = client.patch(
                "/api/budget/cap",
                json={"global_cap_usd": 7.0},
                headers={"Host": "127.0.0.1:9001", "Origin": "http://127.0.0.1:9001"},
            )
            assert same_origin_patch.status_code == 200

            # Cross-port origin mismatch is still blocked
            cross_port_patch = client.patch(
                "/api/budget/cap",
                json={"global_cap_usd": 8.0},
                headers={"Host": "127.0.0.1:9001", "Origin": "http://127.0.0.1:9999"},
            )
            assert cross_port_patch.status_code == 403

    def test_cswsh_websocket_origin_enforcement(self, tmp_path: Path) -> None:
        mgr = _offline_manager(tmp_path)
        _seed_review_campaign(mgr, "ws-sec-1")
        with TestClient(create_app(manager=mgr)) as client:
            # Evil browser origin MUST be closed with 1008 before accept
            with pytest.raises(WebSocketDisconnect) as exc_info:
                with client.websocket_connect(
                    "/api/campaigns/ws-sec-1/stream",
                    headers={"Origin": "https://evil.example"},
                ):
                    pass
            assert exc_info.value.code == 1008

            # Allowed origin succeeds
            with client.websocket_connect(
                "/api/campaigns/ws-sec-1/stream",
                headers={"Origin": "http://127.0.0.1:8000"},
            ) as ws:
                snap = ws.receive_json()
                assert snap["type"] == "snapshot"

            # Non-browser client with no Origin header remains allowed
            with client.websocket_connect("/api/campaigns/ws-sec-1/stream") as ws:
                snap = ws.receive_json()
                assert snap["type"] == "snapshot"

    def test_studio_api_token_protects_api_and_ws_with_exemptions(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OPENXAGENT_HMAC_SECRET", "unit-test-hmac-secret-0123456789abcdef")
        secret_token = "studio-secret-token-xyz-987654"  # noqa: S105  # pragma: allowlist secret
        mgr = _offline_manager(tmp_path)
        ikey = _seed_review_campaign(mgr, "auth-camp")
        hmac_tok = generate_hmac_token(ikey, thread_id="auth-camp", decision="approve")

        app = create_app(manager=mgr, studio_api_token=secret_token)
        with TestClient(app) as client:
            # Exempt endpoints work without Bearer token
            assert client.get("/api/health").status_code == 200
            assert (
                client.get(
                    "/api/x/oauth/callback?error=access_denied", follow_redirects=False
                ).status_code
                == 302
            )
            assert (
                client.get(
                    "/api/campaigns/auth-camp/approve",
                    params={"key": ikey, "token": hmac_tok},
                ).status_code
                == 200
            )

            # Protected endpoints require valid Bearer token
            unauth = client.get("/api/campaigns")
            assert unauth.status_code == 401
            assert unauth.headers["www-authenticate"] == "Bearer"

            wrong = client.get(
                "/api/campaigns",
                headers={"Authorization": "Bearer wrong-token"},
            )
            assert wrong.status_code == 401

            authed = client.get(
                "/api/campaigns",
                headers={"Authorization": f"Bearer {secret_token}"},
            )
            assert authed.status_code == 200

            # WebSocket rejects missing/wrong token with 1008 and accepts ?token= & Bearer header
            with pytest.raises(WebSocketDisconnect) as ws_err:
                with client.websocket_connect("/api/campaigns/auth-camp/stream"):
                    pass
            assert ws_err.value.code == 1008

            with client.websocket_connect(
                f"/api/campaigns/auth-camp/stream?token={secret_token}"
            ) as ws:
                assert ws.receive_json()["type"] == "snapshot"

            with client.websocket_connect(
                "/api/campaigns/auth-camp/stream",
                headers={"Authorization": f"Bearer {secret_token}"},
            ) as ws:
                assert ws.receive_json()["type"] == "snapshot"

    def test_cli_serve_non_loopback_guard_and_base_url_default(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("OPENXAGENT_BASE_URL", raising=False)
        monkeypatch.delenv("OPENXAGENT_STUDIO_API_TOKEN", raising=False)
        s = Settings(_env_file=None)
        assert s.base_url == "http://127.0.0.1:8000"
        assert s.resolved_x_oauth2_redirect_uri == "http://127.0.0.1:8000/api/x/oauth/callback"

        runner = CliRunner()
        get_settings.cache_clear()
        try:
            with (
                patch.object(cli, "get_settings", return_value=s),
                patch("uvicorn.run") as mock_run,
            ):
                res_blocked = runner.invoke(cli.app, ["serve", "--host", "0.0.0.0"])  # noqa: S104
                assert res_blocked.exit_code == 2
                assert "OPENXAGENT_STUDIO_API_TOKEN" in res_blocked.output
                mock_run.assert_not_called()

                res_override = runner.invoke(
                    cli.app,
                    ["serve", "--host", "0.0.0.0", "--allow-unauthenticated-lan"],  # noqa: S104
                )
                assert res_override.exit_code == 0
                mock_run.assert_called_once()

            tok = "strong-token-123"
            authed_settings = Settings(_env_file=None, studio_api_token=tok)
            with (
                patch.object(cli, "get_settings", return_value=authed_settings),
                patch("uvicorn.run") as mock_run2,
            ):
                res_authed = runner.invoke(cli.app, ["serve", "--host", "0.0.0.0"])  # noqa: S104
                assert res_authed.exit_code == 0
                mock_run2.assert_called_once()
        finally:
            get_settings.cache_clear()


# ---------------------------------------------------------------------------
# Additional Hardening Controls: SVG, Backup, Postgres, Catalog, PII, SQLite
# ---------------------------------------------------------------------------


class TestAdditionalHardeningControls:
    """Verify SVG XML sanitizer, backup caps, Postgres serde, catalog redirects, PII, & SQLite."""

    def test_svg_xml_sanitizer_strips_active_elements_xxe_and_external_use(self) -> None:
        malicious_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" '
            'xmlns:xlink="http://www.w3.org/1999/xlink" '
            'viewBox="0 0 100 100" onload="alert(1)">'
            "<script>alert(1)</script>"
            "<foreignObject><div>xss</div></foreignObject>"
            '<iframe src="https://evil.example"/>'
            '<animate attributeName="x" from="0" to="10" onbegin="alert(2)"/>'
            '<set attributeName="href" to="javascript:alert(3)"/>'
            "<style>@import url(https://evil.example/leak.css);</style>"
            '<use xlink:href="https://evil.example/sprite.svg#icon"/>'
            '<use href="#local-shape"/>'
            '<a href="data:text/html,alert(4)">'
            '<rect id="local-shape" width="20" height="20" onclick="boom()" '
            'style="background:url(https://evil.example/t)"/>'
            "</a>"
            "</svg>"
        )
        clean = sanitize_svg(malicious_svg)
        lower = clean.lower()
        for forbidden in (
            "<script",
            "foreignobject",
            "<iframe",
            "<animate",
            "<set",
            "<style",
            "onload",
            "onclick",
            "onbegin",
            "javascript:",
            "data:text/html",
            "evil.example",
        ):
            assert forbidden not in lower, f"Forbidden token survived SVG sanitization: {forbidden}"
        assert "#local-shape" in clean
        assert "<rect" in clean

        # Malformed XML returns safe empty SVG
        assert sanitize_svg("<svg><script>broken") == (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024" />'
        )

        # XXE payload is cleanly rejected by defusedxml without leaking files
        xxe = (
            '<?xml version="1.0"?>'
            '<!DOCTYPE svg [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
            '<svg xmlns="http://www.w3.org/2000/svg"><text>&xxe;</text></svg>'
        )
        clean_xxe = sanitize_svg(xxe)
        assert "root:" not in clean_xxe
        assert "<svg" in clean_xxe

    def test_backup_restore_blocks_symlink_wrong_entry_oversize_and_bad_schema(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        store = MagicMock()

        # 1. Symlink named data.json rejected
        sym_tar = tmp_path / "symlink.tar.gz"
        with tarfile.open(sym_tar, "w:gz") as tar:
            info = tarfile.TarInfo(name="data.json")
            info.type = tarfile.SYMTYPE
            info.linkname = "/etc/passwd"
            tar.addfile(info)
        with pytest.raises(ValueError, match="regular file"):
            restore_snapshot(store, sym_tar)

        # 2. Missing exact data.json entry rejected
        wrong_tar = tmp_path / "wrong.tar.gz"
        with tarfile.open(wrong_tar, "w:gz") as tar:
            payload = b'{"collections": []}'
            info = tarfile.TarInfo(name="../data.json")
            info.size = len(payload)
            tar.addfile(info, io.BytesIO(payload))
        with pytest.raises(ValueError, match="missing required regular file"):
            restore_snapshot(store, wrong_tar)

        # 3. Decompression bomb cap enforced
        bomb_tar = tmp_path / "bomb.tar.gz"
        with tarfile.open(bomb_tar, "w:gz") as tar:
            payload = b"A" * 2048
            info = tarfile.TarInfo(name="data.json")
            info.size = len(payload)
            tar.addfile(info, io.BytesIO(payload))
        monkeypatch.setattr("openxagent.memory.backup._MAX_RESTORE_BYTES", 512)
        with pytest.raises(ValueError, match="exceeds maximum allowed size"):
            restore_snapshot(store, bomb_tar)

        # 4. Schema validation runs before store.load_collections
        monkeypatch.setattr("openxagent.memory.backup._MAX_RESTORE_BYTES", 50 * 1024 * 1024)
        bad_schema_tar = tmp_path / "bad_schema.tar.gz"
        with tarfile.open(bad_schema_tar, "w:gz") as tar:
            payload = json.dumps({"version": 999, "collections": "not-a-list"}).encode("utf-8")
            info = tarfile.TarInfo(name="data.json")
            info.size = len(payload)
            tar.addfile(info, io.BytesIO(payload))
        with pytest.raises(jsonschema.ValidationError):
            restore_snapshot(store, bad_schema_tar)
        store.load_collections.assert_not_called()

    @pytest.mark.asyncio
    async def test_postgres_checkpointers_pass_strict_serde(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from openxagent.graph import postgres_checkpointer as pg_mod

        fake_serde = object()
        monkeypatch.setattr(
            "openxagent.graph.checkpointer.build_checkpoint_serializer",
            lambda: fake_serde,
        )

        sync_calls: list[dict[str, Any]] = []
        async_calls: list[dict[str, Any]] = []

        class _FakeSyncSaver:
            def __init__(self, conn: Any, *, serde: Any = None) -> None:
                sync_calls.append({"conn": conn, "serde": serde})

            def setup(self) -> None:
                pass

        class _FakeAsyncSaver:
            def __init__(self, conn: Any, *, serde: Any = None) -> None:
                async_calls.append({"conn": conn, "serde": serde})

            async def setup(self) -> None:
                pass

        fake_psycopg = ModuleType("psycopg")
        fake_psycopg.connect = lambda dsn: ("sync-conn", dsn)  # type: ignore[attr-defined]
        fake_async_conn = MagicMock()
        fake_async_conn.connect = AsyncMock(return_value=("async-conn", "dsn"))
        fake_psycopg.AsyncConnection = fake_async_conn  # type: ignore[attr-defined]

        fake_pg_pkg = ModuleType("langgraph.checkpoint.postgres")
        fake_pg_pkg.PostgresSaver = _FakeSyncSaver  # type: ignore[attr-defined]
        fake_pg_aio = ModuleType("langgraph.checkpoint.postgres.aio")
        fake_pg_aio.AsyncPostgresSaver = _FakeAsyncSaver  # type: ignore[attr-defined]

        monkeypatch.setitem(sys.modules, "psycopg", fake_psycopg)
        monkeypatch.setitem(sys.modules, "langgraph.checkpoint.postgres", fake_pg_pkg)
        monkeypatch.setitem(sys.modules, "langgraph.checkpoint.postgres.aio", fake_pg_aio)

        pg_mod._create_postgres_saver("postgresql://localhost/test")
        await pg_mod.create_async_postgres_saver("postgresql://localhost/test")

        assert len(sync_calls) == 1 and sync_calls[0]["serde"] is fake_serde
        assert len(async_calls) == 1 and async_calls[0]["serde"] is fake_serde

    @pytest.mark.asyncio
    async def test_catalog_service_disables_http_redirects(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        redirect_flags: list[bool] = []

        class _RecordingClient:
            def __init__(self, **kwargs: Any) -> None:
                redirect_flags.append(bool(kwargs.get("follow_redirects", True)))

            async def get(self, *_a: Any, **_kw: Any) -> Any:
                raise httpx.ConnectError("offline")

            async def aclose(self) -> None:
                pass

        monkeypatch.setattr("openxagent.llm.catalog.httpx.AsyncClient", _RecordingClient)
        svc = ModelCatalogService(gemini_api_key="gem-test-key")  # pragma: allowlist secret
        await svc.get_catalog("openrouter", refresh=True)
        await svc.get_catalog("gemini", refresh=True)
        assert redirect_flags == [False, False]

    def test_expanded_secret_redaction_patterns(self) -> None:
        scrubber = PIIScrubber()
        mem_regex = RegexPass()
        secrets_samples = [
            "AIzaSyAbCdEfGhIjKlMnOpQrStUvWxYz0123456",  # pragma: allowlist secret
            "AAAAAAAAAAAAAAAAAAAAABcDeFgHiJkLmNoPqRsTuVwXyZ1234",  # pragma: allowlist secret
            "ghp_abcdefghijklmnopqrstuvwxyz0123456789",  # pragma: allowlist secret
            "gho_abcdefghijklmnopqrstuvwxyz0123456789",  # pragma: allowlist secret
            "github_pat_abcdefghijklmnopqrstuvwxyz0123456789",  # pragma: allowlist secret
            "AKIAIOSFODNN7EXAMPLE",  # pragma: allowlist secret
            "sk-lf-12345678-1234-1234-1234-1234567890ab",  # pragma: allowlist secret
            "pk-lf-12345678-1234-1234-1234-1234567890ab",  # pragma: allowlist secret
            "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.payload.sig",  # pragma: allowlist secret
        ]
        for secret in secrets_samples:
            text = f"leaked={secret} end"
            scrubbed = scrubber.scrub(text)
            assert secret not in scrubbed, f"PIIScrubber missed secret: {secret}"
            assert "[REDACTED:API_KEY]" in scrubbed
            mem_scrubbed = mem_regex.redact(text)
            assert secret not in mem_scrubbed, f"RegexPass missed secret: {secret}"
            assert "[REDACTED:API_KEY]" in mem_scrubbed

    def test_x_token_store_uses_memory_journal_and_oauth_callback_sanitizes_errors(
        self, tmp_path: Path
    ) -> None:
        db = tmp_path / "x_tokens.sqlite"
        store = XTokenStore(db)
        store.save(access_token="tok-123", refresh_token="ref-456")  # noqa: S106
        conn = store._connect(create=False)
        assert conn is not None
        try:
            mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
            assert str(mode).lower() == "memory"
        finally:
            conn.close()

        mgr = _offline_manager(tmp_path)
        mgr.complete_x_oauth_callback = AsyncMock(  # type: ignore[method-assign]
            side_effect=RuntimeError("raw-db-secret-connection-string")
        )
        with TestClient(create_app(manager=mgr)) as client:
            resp = client.get(
                "/api/x/oauth/callback",
                params={"code": "c1", "state": "s1"},
                follow_redirects=False,
            )
            assert resp.status_code == 302
            loc = resp.headers["location"]
            assert "raw-db-secret-connection-string" not in loc
            assert "x_error=" in loc

    @pytest.mark.asyncio
    async def test_email_adapter_always_passes_verified_ssl_context(self) -> None:
        payload = NotificationPayload(
            thread_id="t1",
            draft_summary="summary",
            critic_score=90.0,
            critic_target=85.0,
            safety_verdict="passed",
            platform="x",
            iteration_count="{}",
            approve_url="http://127.0.0.1:8000/a",
            reject_url="http://127.0.0.1:8000/r",
            feedback_url="http://127.0.0.1:8000/f",
            draft_hash="sha256:abc",
        )
        mock_ctx = MagicMock()
        with patch(
            "openxagent.tools.notifications.smtplib.SMTP_SSL", return_value=mock_ctx
        ) as ssl_cls:
            res = await EmailAdapter("smtp.example.com", 465, "u", "p", "a@b.com", "c@d.com").send(
                payload
            )
            assert res.ok is True
            assert isinstance(ssl_cls.call_args.kwargs["context"], ssl.SSLContext)

    def test_paths_wheel_fallback_and_py_typed_marker(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # PEP 561 marker exists in package source
        py_typed = Path(_paths.__file__).resolve().parent / "py.typed"
        assert py_typed.is_file()

        # When repo-root dirs are absent (wheel install outside git checkout),
        # resolve_config_dir & resolve_prompts_dir fall back to _bundled/.
        fake_root = tmp_path / "no_git_checkout"
        fake_bundled = tmp_path / "site_packages" / "openxagent" / "_bundled"
        (fake_bundled / "config").mkdir(parents=True)
        (fake_bundled / "prompts" / "v1.0").mkdir(parents=True)

        monkeypatch.setattr(_paths, "_REPO_ROOT", fake_root)
        monkeypatch.setattr(
            _paths,
            "_bundled_path",
            lambda *parts: fake_bundled.joinpath(*parts),
        )
        assert _paths.resolve_config_dir() == fake_bundled / "config"
        assert _paths.resolve_prompts_dir("v1.0") == fake_bundled / "prompts" / "v1.0"
