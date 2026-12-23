"""FastAPI application factory serving the openxagent API and React Studio SPA."""

from contextlib import asynccontextmanager
import hmac
from http import HTTPStatus
import json
from pathlib import Path
import re
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse

from openxagent.settings import get_settings, resolve_data_path
from openxagent.web.manager import CampaignManager, ModelCatalogProtocol
from openxagent.web.routes import api_router, is_origin_allowed

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Awaitable, Callable

_DEFAULT_STATIC_DIR = Path(__file__).resolve().parent / "static"
_DEFAULT_CORS_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
]
_MUTATING_HTTP_METHODS: frozenset[str] = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_ALLOWED_FETCH_SITES: frozenset[str] = frozenset({"same-origin", "same-site", "none"})
_BEARER_PREFIX_LEN = 7
_DEFAULT_CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com data:; "
    "img-src 'self' data: blob: https:; "
    "media-src 'self' data: blob:; "
    "connect-src 'self' ws: wss:; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)
_HMAC_CALLBACK_PATH_RE = re.compile(r"^/api/campaigns/[^/]+/(?:approve|reject)$")
_TOKEN_AUTH_EXEMPT_PATHS: frozenset[str] = frozenset(
    {
        "/api/health",
        "/api/x/oauth/callback",
    }
)
_SECURITY_HEADER_DEFAULTS: tuple[tuple[bytes, bytes], ...] = (
    (b"x-frame-options", b"DENY"),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"content-security-policy", _DEFAULT_CSP.encode("ascii")),
)
_PLACEHOLDER_HTML = """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>openxagent X Studio</title></head>
<body style="font-family:system-ui,sans-serif;background:#09090b;color:#fafafa;padding:2rem;">
  <h1>openxagent X Studio API</h1>
  <p>Frontend bundle not built yet. Run <code>npm run build</code> in
  <code>frontend/</code> to populate <code>src/openxagent/web/static/</code>.</p>
  <p><a href="/api/health" style="color:#1d9bf0;">/api/health</a> ·
     <a href="/api/providers/models" style="color:#1d9bf0;">/api/providers/models</a> ·
     <a href="/docs" style="color:#1d9bf0;">/docs</a></p>
</body>
</html>
"""


def _is_token_auth_exempt(path: str) -> bool:
    """Return True iff *path* is exempt from optional ``OPENXAGENT_STUDIO_API_TOKEN`` auth."""
    return path in _TOKEN_AUTH_EXEMPT_PATHS or bool(_HMAC_CALLBACK_PATH_RE.match(path))


def _header_value(headers: list[tuple[bytes, bytes]], name: bytes) -> str:
    """Return the first decoded HTTP header value matching lowercase *name*."""
    for raw_k, raw_v in headers:
        if raw_k.lower() == name:
            return raw_v.decode("latin-1").strip()
    return ""


async def _send_json_error(
    send: Callable[[dict[str, Any]], Awaitable[None]],
    status: int,
    detail: str,
    *,
    extra_headers: tuple[tuple[bytes, bytes], ...] = (),
) -> None:
    """Write a complete ASGI JSON error response with standard security headers."""
    body = json.dumps({"detail": detail}).encode("utf-8")
    headers: list[tuple[bytes, bytes]] = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode("ascii")),
        *_SECURITY_HEADER_DEFAULTS,
        *extra_headers,
    ]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body, "more_body": False})


class _SecurityMiddleware:
    """ASGI middleware enforcing CSRF checks, optional Bearer auth, and security headers."""

    def __init__(
        self,
        app: Callable[[dict[str, Any], Any, Any], Awaitable[None]],
        *,
        allowed_origins: frozenset[str],
        studio_api_token: str = "",
    ) -> None:
        self._app = app
        self._allowed_origins = allowed_origins
        self._studio_api_token = studio_api_token.strip()

    async def __call__(
        self,
        scope: dict[str, Any],
        receive: Callable[[], Awaitable[dict[str, Any]]],
        send: Callable[[dict[str, Any]], Awaitable[None]],
    ) -> None:
        if scope.get("type") != "http":
            await self._app(scope, receive, send)
            return

        method = str(scope.get("method", "GET")).upper()
        path = str(scope.get("path", ""))
        raw_headers: list[tuple[bytes, bytes]] = list(scope.get("headers") or ())

        # 1. Cross-site CSRF Origin / Sec-Fetch-Site checks.
        origin = _header_value(raw_headers, b"origin")
        host_header = _header_value(raw_headers, b"host")
        scheme = str(scope.get("scheme", "http"))
        if (
            method in _MUTATING_HTTP_METHODS
            and origin
            and not is_origin_allowed(
                origin,
                host=host_header,
                scheme=scheme,
                allowed_origins=self._allowed_origins,
            )
        ):
            await _send_json_error(
                send,
                int(HTTPStatus.FORBIDDEN),
                "Cross-origin request rejected",
            )
            return

        if path == "/api/x/oauth/start":
            if origin and not is_origin_allowed(
                origin,
                host=host_header,
                scheme=scheme,
                allowed_origins=self._allowed_origins,
            ):
                await _send_json_error(
                    send,
                    int(HTTPStatus.FORBIDDEN),
                    "Cross-origin OAuth start rejected",
                )
                return
            fetch_site = _header_value(raw_headers, b"sec-fetch-site").lower()
            if fetch_site and fetch_site not in _ALLOWED_FETCH_SITES:
                await _send_json_error(
                    send,
                    int(HTTPStatus.FORBIDDEN),
                    "Cross-site OAuth start rejected",
                )
                return

        # 2. Optional Studio API Bearer token authentication.
        if (
            self._studio_api_token
            and method != "OPTIONS"
            and path.startswith("/api/")
            and not _is_token_auth_exempt(path)
        ):
            auth = _header_value(raw_headers, b"authorization")
            is_bearer = (
                len(auth) > _BEARER_PREFIX_LEN and auth[:_BEARER_PREFIX_LEN].lower() == "bearer "
            )
            supplied = auth[_BEARER_PREFIX_LEN:].strip() if is_bearer else ""
            if not supplied or not hmac.compare_digest(supplied, self._studio_api_token):
                await _send_json_error(
                    send,
                    int(HTTPStatus.UNAUTHORIZED),
                    "Missing or invalid Studio API token",
                    extra_headers=((b"www-authenticate", b"Bearer"),),
                )
                return

        # 3. Attach baseline security headers without overriding stricter route CSP (e.g. SVG).
        async def _send_with_security_headers(message: dict[str, Any]) -> None:
            if message.get("type") == "http.response.start":
                resp_headers = list(message.get("headers") or ())
                existing = {k.lower() for k, _ in resp_headers}
                for header_name, header_val in _SECURITY_HEADER_DEFAULTS:
                    if header_name not in existing:
                        resp_headers.append((header_name, header_val))
                message = {**message, "headers": resp_headers}
            await send(message)

        await self._app(scope, receive, _send_with_security_headers)


def _resolve_static_asset(static_root: Path, requested_path: str) -> Path | None:
    """Resolve a static file inside ``static_root`` while blocking path traversal."""
    cleaned = unquote(requested_path).lstrip("/")
    if not static_root.is_dir() or not cleaned:
        return None
    if ".." in cleaned or "\\" in cleaned or "\x00" in cleaned:
        return None
    if any(part in {"..", "."} or part.startswith(".") for part in Path(cleaned).parts):
        return None
    root_resolved = static_root.resolve()
    try:
        candidate = (root_resolved / cleaned).resolve()
    except OSError:
        return None
    if not candidate.is_relative_to(root_resolved) or candidate == root_resolved:
        return None
    return candidate if candidate.is_file() else None


def create_app(
    *,
    manager: CampaignManager | None = None,
    catalog_service: ModelCatalogProtocol | None = None,
    static_dir: Path | None = None,
    cors_origins: list[str] | None = None,
    studio_api_token: str | None = None,
) -> FastAPI:
    """Create and configure the openxagent FastAPI application.

    Args:
        manager: Optional pre-configured ``CampaignManager`` (supports full offline
            dependency injection for tests). Defaults to a durable SQLite-backed
            manager wired from ``Settings`` under ``data/``.
        catalog_service: Optional ``ModelCatalogService`` (or compatible protocol)
            injected for deterministic offline tests of ``GET /api/providers/models``.
        static_dir: Directory containing the built React SPA assets (defaults to
            ``src/openxagent/web/static/``).
        cors_origins: Allowed CORS origins (defaults to localhost Vite + Uvicorn).
        studio_api_token: Optional Bearer token protecting ``/api/*`` & WS routes.
            Defaults to ``Settings.studio_api_token`` (``OPENXAGENT_STUDIO_API_TOKEN``).

    Returns:
        Configured ``FastAPI`` ASGI application ready for Uvicorn or ``TestClient``.
    """
    settings = get_settings()
    if manager is not None:
        campaign_manager = manager
        if catalog_service is not None:
            campaign_manager.set_catalog_service(catalog_service)
    else:
        load_dotenv(override=False)
        settings = get_settings()
        campaign_manager = CampaignManager(
            campaigns_db_path=resolve_data_path(settings.campaigns_db_path, "campaigns.sqlite"),
            checkpoints_db_path=resolve_data_path(
                settings.checkpointer.sqlite_path, "checkpoints.sqlite"
            ),
            cost_ledger_db_path=resolve_data_path(settings.cost_ledger_path, "cost_ledger.sqlite"),
            drafts_dir=resolve_data_path(settings.drafts_dir, "drafts"),
            chroma_path=resolve_data_path(settings.chroma_path, "chroma_data"),
            x_token_store_path=resolve_data_path(settings.x_token_store_path, "x_tokens.sqlite"),
            catalog_service=catalog_service,
            global_budget_cap_usd=settings.global_cost_cap_usd,
        )
    resolved_static_dir = Path(static_dir) if static_dir is not None else _DEFAULT_STATIC_DIR
    resolved_origins = (
        list(cors_origins) if cors_origins is not None else list(_DEFAULT_CORS_ORIGINS)
    )
    normalized_origins = frozenset(o.rstrip("/").lower() for o in resolved_origins)
    resolved_api_token = (
        studio_api_token.strip()
        if studio_api_token is not None
        else settings.studio_api_token.strip()
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        await campaign_manager.startup()
        try:
            yield
        finally:
            await campaign_manager.shutdown()

    app = FastAPI(
        title="openxagent X Studio",
        version="0.2.0",
        description=(
            "X-only multi-agent content studio powered by Gemini 4 Neon, "
            "Nano Banana 3, and Google Omni 1.2 Flash across OpenRouter and Direct Gemini API."
        ),
        lifespan=lifespan,
    )
    app.state.campaign_manager = campaign_manager
    app.state.cors_origins = normalized_origins
    app.state.studio_api_token = resolved_api_token

    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(
        _SecurityMiddleware,
        allowed_origins=normalized_origins,
        studio_api_token=resolved_api_token,
    )

    app.include_router(api_router)

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_spa(full_path: str) -> Response:
        """Serve built React static assets or fall back to ``index.html`` for client routes."""
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(
                status_code=HTTPStatus.NOT_FOUND,
                detail="API route not found",
            )

        decoded = unquote(full_path)
        if ".." in decoded or "\\" in decoded or "\x00" in decoded:
            raise HTTPException(
                status_code=HTTPStatus.BAD_REQUEST,
                detail="Invalid static asset path",
            )

        asset = _resolve_static_asset(resolved_static_dir, full_path)
        if asset is not None:
            return FileResponse(asset)

        index_file = resolved_static_dir / "index.html"
        if index_file.is_file():
            return FileResponse(index_file, media_type="text/html")

        return HTMLResponse(content=_PLACEHOLDER_HTML, status_code=HTTPStatus.OK)

    return app
