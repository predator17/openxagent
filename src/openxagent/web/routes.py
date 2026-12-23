"""FastAPI REST, HMAC callback, media streaming, and WebSocket routes."""

import asyncio
from contextlib import suppress
import hmac
import html
from http import HTTPStatus
import mimetypes
from pathlib import Path
from typing import TYPE_CHECKING, Annotated
from urllib.parse import parse_qs, quote, urlparse

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
import structlog

from openxagent.tools.publishing.x_oauth import XOAuthError
from openxagent.web.manager import (
    CampaignBudgetError,
    CampaignConflictError,
    CampaignManager,
    CampaignNotFoundError,
    CampaignValidationError,
    HmacVerificationError,
    MediaGenerationError,
    PublishExecutionError,
    XOAuthConfigurationError,
)
from openxagent.web.schemas import (
    BudgetCapUpdateRequest,
    BudgetResponse,
    CampaignDetail,
    CampaignListResponse,
    CreateCampaignRequest,
    CreateCampaignResponse,
    DeleteCampaignResponse,
    HealthResponse,
    HmacDecisionResponse,
    PatchThreadRequest,
    PipelineEventItem,
    PolishRequest,
    ProviderModelsResponse,
    ProviderName,
    PublishCampaignRequest,
    RegenerateMediaRequest,
    RegenerateMediaResponse,
    ResumeCampaignRequest,
    ReviewRequest,
    SelectTopicRequest,
    XAuthHost,
    XConnectionStatusResponse,
    XOAuthCompleteRequest,
    XOAuthDisconnectResponse,
    XOAuthStartResponse,
    XSaveCredentialsRequest,
    XVerifyResponse,
    utc_now_iso,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

logger = structlog.get_logger(__name__)

api_router = APIRouter(prefix="/api", tags=["openxagent-studio"])

_MEDIA_KIND_MAP: dict[str, str] = {
    "image": "images",
    "images": "images",
    "video": "videos",
    "videos": "videos",
}
_MIME_OVERRIDES: dict[str, str] = {
    ".png": "image/png",
    ".webp": "image/webp",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".svg": "image/svg+xml",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
}
_ALLOWED_MEDIA_EXTENSIONS: frozenset[str] = frozenset(_MIME_OVERRIDES)
_STREAM_CHUNK_BYTES = 65_536
_WS_CLOSE_POLICY_VIOLATION = 1008
_WS_CLOSE_NOT_FOUND = 4404
_DEFAULT_ALLOWED_WS_ORIGINS: frozenset[str] = frozenset(
    {
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    }
)


def get_manager(request: Request) -> CampaignManager:
    """Retrieve the application-scoped ``CampaignManager`` from FastAPI app state."""
    manager: CampaignManager = request.app.state.campaign_manager
    return manager


ManagerDep = Annotated[CampaignManager, Depends(get_manager)]
KeyQuery = Annotated[str, Query(min_length=1, description="Checkpoint idempotency key")]
TokenQuery = Annotated[str, Query(min_length=1, description="HMAC-SHA256 signature token")]
ProviderQuery = Annotated[
    ProviderName,
    Query(description="AI provider catalog to query ('openrouter' or 'gemini')"),
]
RefreshQuery = Annotated[
    bool,
    Query(description="Force refresh of the live provider model catalog bypassing TTL cache"),
]


def _raise_http(exc: Exception) -> None:
    """Map domain exceptions from ``CampaignManager`` onto clean HTTP status codes."""
    if isinstance(exc, CampaignNotFoundError):
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=str(exc)) from exc
    if isinstance(exc, CampaignConflictError):
        raise HTTPException(status_code=HTTPStatus.CONFLICT, detail=str(exc)) from exc
    if isinstance(exc, CampaignValidationError):
        raise HTTPException(status_code=HTTPStatus.UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    if isinstance(exc, HmacVerificationError):
        raise HTTPException(status_code=HTTPStatus.FORBIDDEN, detail=str(exc)) from exc
    if isinstance(exc, CampaignBudgetError):
        raise HTTPException(status_code=HTTPStatus.PAYMENT_REQUIRED, detail=str(exc)) from exc
    if isinstance(exc, MediaGenerationError):
        raise HTTPException(status_code=HTTPStatus.BAD_GATEWAY, detail=str(exc)) from exc
    if isinstance(exc, PublishExecutionError):
        status = (
            HTTPStatus.BAD_REQUEST if exc.code == "credentials_missing" else HTTPStatus.BAD_GATEWAY
        )
        raise HTTPException(
            status_code=status,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc
    if isinstance(exc, XOAuthConfigurationError):
        raise HTTPException(status_code=HTTPStatus.BAD_REQUEST, detail=str(exc)) from exc
    if isinstance(exc, XOAuthError):
        raise HTTPException(status_code=HTTPStatus.BAD_GATEWAY, detail=str(exc)) from exc
    if isinstance(exc, HTTPException):
        raise exc
    logger.exception("api_unhandled_exception", error_type=type(exc).__name__)
    raise HTTPException(
        status_code=HTTPStatus.INTERNAL_SERVER_ERROR,
        detail="Internal server error. Check server logs for details.",
    ) from exc


def _extract_oauth_callback_params(
    body: XOAuthCompleteRequest,
) -> tuple[str | None, str | None, str | None, str | None]:
    """Extract ``(code, state, error, error_description)`` from request body or callback URL."""
    code = (body.code or "").strip() or None
    state = (body.state or "").strip() or None
    error: str | None = None
    error_description: str | None = None

    raw_url = (body.callback_url or "").strip()
    if raw_url:
        parsed = urlparse(raw_url)
        query_str = parsed.query
        if not query_str and "?" not in raw_url and "://" not in raw_url and "=" in raw_url:
            query_str = raw_url
        params = parse_qs(query_str, keep_blank_values=False)
        code = code or (params.get("code", [""])[0].strip() or None)
        state = state or (params.get("state", [""])[0].strip() or None)
        error = params.get("error", [""])[0].strip() or None
        error_description = params.get("error_description", [""])[0].strip() or None

    return code, state, error, error_description


# ---------------------------------------------------------------------------
# Health, Provider Catalog & Budget
# ---------------------------------------------------------------------------


@api_router.get("/health", response_model=HealthResponse)
async def health_check(manager: ManagerDep) -> HealthResponse:
    """Return runtime health, default models/thinking level, and provider credential status."""
    return await manager.get_health()


# ---------------------------------------------------------------------------
# X (Twitter) OAuth 2.0 PKCE & Account Connection
# ---------------------------------------------------------------------------


@api_router.get("/x/status", response_model=XConnectionStatusResponse)
async def x_connection_status(manager: ManagerDep) -> XConnectionStatusResponse:
    """Return current X User-Context publishing readiness and OAuth configuration status."""
    return await manager.get_x_status()


@api_router.post("/x/verify", response_model=XVerifyResponse)
async def x_verify_credentials(manager: ManagerDep) -> XVerifyResponse:
    """Verify configured X User-Context credentials live against ``GET /2/users/me``."""
    return await manager.verify_x_connection()


@api_router.post("/x/credentials", response_model=XConnectionStatusResponse)
async def x_save_credentials(
    body: XSaveCredentialsRequest,
    manager: ManagerDep,
) -> XConnectionStatusResponse:
    """Validate, optionally verify live, and store X User-Context credentials in SQLite."""
    try:
        return await manager.save_x_credentials(body)
    except Exception as exc:
        _raise_http(exc)
        raise


@api_router.get("/x/oauth/start", response_model=XOAuthStartResponse)
async def x_oauth_start(
    manager: ManagerDep,
    redirect_uri: Annotated[
        str | None,
        Query(description="Optional loopback callback URI override"),
    ] = None,
    include_media_scope: Annotated[
        bool,
        Query(description="Include media.write OAuth 2.0 scope (default true)"),
    ] = True,
    auth_host: Annotated[
        XAuthHost,
        Query(description="X browser authorization host ('x.com' or 'twitter.com')"),
    ] = "x.com",
) -> XOAuthStartResponse:
    """Generate a PKCE S256 challenge and return the X OAuth 2.0 browser authorize URL."""
    try:
        return await manager.start_x_oauth(
            redirect_uri=redirect_uri,
            include_media_scope=include_media_scope,
            auth_host=auth_host,
        )
    except Exception as exc:
        _raise_http(exc)
        raise


@api_router.get("/x/oauth/callback")
async def x_oauth_callback(
    manager: ManagerDep,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    error_description: str | None = None,
) -> RedirectResponse:
    """Handle X OAuth 2.0 PKCE browser callback, persist tokens, and redirect to Studio."""
    logger.info("x_oauth_callback_received", has_code=bool(code), has_error=bool(error))
    if error:
        reason = error_description or error
        logger.warning("x_oauth_callback_failed", error=reason)
        return RedirectResponse(
            url=f"/?x_error={quote(reason, safe='')}",
            status_code=HTTPStatus.FOUND,
        )
    if not code or not state:
        reason = "Missing OAuth code or state parameter"
        logger.warning("x_oauth_callback_failed", error=reason)
        return RedirectResponse(
            url=f"/?x_error={quote(reason, safe='')}",
            status_code=HTTPStatus.FOUND,
        )
    try:
        await manager.complete_x_oauth_callback(code=code, state=state)
    except XOAuthError as exc:
        logger.warning("x_oauth_callback_failed", error=str(exc))
        return RedirectResponse(
            url=f"/?x_error={quote(str(exc), safe='')}",
            status_code=HTTPStatus.FOUND,
        )
    except Exception:
        logger.exception("x_oauth_callback_unexpected_error")
        safe_msg = quote("X authentication failed unexpectedly. Check server logs.", safe="")
        return RedirectResponse(
            url=f"/?x_error={safe_msg}",
            status_code=HTTPStatus.FOUND,
        )
    return RedirectResponse(url="/?x_connected=1", status_code=HTTPStatus.FOUND)


@api_router.post("/x/oauth/complete", response_model=XConnectionStatusResponse)
async def x_oauth_complete(
    body: XOAuthCompleteRequest,
    manager: ManagerDep,
) -> XConnectionStatusResponse:
    """Complete X OAuth 2.0 PKCE exchange from a pasted callback URL or ``code`` + ``state``."""
    code, state, error, error_description = _extract_oauth_callback_params(body)
    logger.info("x_oauth_callback_received", has_code=bool(code), has_error=bool(error))
    if error:
        reason = error_description or error
        logger.warning("x_oauth_callback_failed", error=reason)
        raise HTTPException(status_code=HTTPStatus.BAD_REQUEST, detail=reason)
    if not code or not state:
        reason = (
            "Missing OAuth code or state parameter. "
            "Paste the full redirected callback URL containing both code and state."
        )
        logger.warning("x_oauth_callback_failed", error=reason)
        raise HTTPException(status_code=HTTPStatus.BAD_REQUEST, detail=reason)
    try:
        await manager.complete_x_oauth_callback(code=code, state=state)
    except Exception as exc:
        _raise_http(exc)
        raise
    return await manager.get_x_status()


@api_router.post("/x/disconnect", response_model=XOAuthDisconnectResponse)
async def x_oauth_disconnect(manager: ManagerDep) -> XOAuthDisconnectResponse:
    """Clear stored X OAuth 2.0 and OAuth 1.0a credentials from the local SQLite store."""
    return await manager.disconnect_x()


@api_router.get("/providers/models", response_model=ProviderModelsResponse)
async def list_provider_models(
    manager: ManagerDep,
    provider: ProviderQuery = "openrouter",
    refresh: RefreshQuery = False,
) -> ProviderModelsResponse:
    """Return live or cached reasoning, image, and video model catalogs for ``provider``."""
    return await manager.get_provider_models(provider=provider, refresh=refresh)


@api_router.get("/budget", response_model=BudgetResponse)
async def get_budget(manager: ManagerDep) -> BudgetResponse:
    """Return cumulative global spend, cap, modality/model breakdowns, and call ledger."""
    return await manager.get_budget()


@api_router.patch("/budget/cap", response_model=BudgetResponse)
async def update_budget_cap(
    body: BudgetCapUpdateRequest,
    manager: ManagerDep,
) -> BudgetResponse:
    """Update and persist the studio global budget cap in USD."""
    try:
        return await manager.update_global_budget_cap(body.global_cap_usd)
    except Exception as exc:
        _raise_http(exc)
        raise


# ---------------------------------------------------------------------------
# Campaigns CRUD & Workflow Actions
# ---------------------------------------------------------------------------


@api_router.get("/campaigns", response_model=CampaignListResponse)
async def list_campaigns(manager: ManagerDep) -> CampaignListResponse:
    """List durable campaigns ordered newest-first alongside global budget totals."""
    return await manager.list_campaigns()


@api_router.post(
    "/campaigns",
    response_model=CreateCampaignResponse,
    status_code=HTTPStatus.CREATED,
)
async def create_campaign(
    body: CreateCampaignRequest,
    manager: ManagerDep,
) -> CreateCampaignResponse:
    """Create a new X campaign and launch its async LangGraph pipeline."""
    try:
        return await manager.create_campaign(body)
    except Exception as exc:
        _raise_http(exc)
        raise


@api_router.get("/campaigns/{thread_id}", response_model=CampaignDetail)
async def get_campaign(thread_id: str, manager: ManagerDep) -> CampaignDetail:
    """Return the complete campaign workspace state for ``thread_id``."""
    try:
        return await manager.get_campaign(thread_id)
    except Exception as exc:
        _raise_http(exc)
        raise


@api_router.post("/campaigns/{thread_id}/resume", response_model=CampaignDetail)
async def resume_campaign(
    thread_id: str,
    manager: ManagerDep,
    body: ResumeCampaignRequest | None = None,
) -> CampaignDetail:
    """Resume any interrupted, failed, or capped campaign from its saved LangGraph checkpoint."""
    try:
        return await manager.resume_campaign(thread_id, body)
    except Exception as exc:
        _raise_http(exc)
        raise


@api_router.post("/campaigns/{thread_id}/select-topic", response_model=CampaignDetail)
async def select_topic(
    thread_id: str,
    body: SelectTopicRequest,
    manager: ManagerDep,
) -> CampaignDetail:
    """Choose one of the proposed angles and resume the LangGraph topic interrupt."""
    try:
        return await manager.select_topic(thread_id, body)
    except Exception as exc:
        _raise_http(exc)
        raise


@api_router.patch("/campaigns/{thread_id}/thread", response_model=CampaignDetail)
async def patch_thread(
    thread_id: str,
    body: PatchThreadRequest,
    manager: ManagerDep,
) -> CampaignDetail:
    """Save inline user edits to X thread posts and tweet-to-media attachments."""
    try:
        return await manager.patch_thread(thread_id, body)
    except Exception as exc:
        _raise_http(exc)
        raise


@api_router.post("/campaigns/{thread_id}/polish", response_model=CampaignDetail)
async def polish_thread(
    thread_id: str,
    body: PolishRequest,
    manager: ManagerDep,
) -> CampaignDetail:
    """Polish the full X thread or a targeted tweet with the campaign's reasoning model."""
    try:
        return await manager.polish_thread(thread_id, body)
    except Exception as exc:
        _raise_http(exc)
        raise


@api_router.post(
    "/campaigns/{thread_id}/media/regenerate",
    response_model=RegenerateMediaResponse,
)
async def regenerate_media(
    thread_id: str,
    body: RegenerateMediaRequest,
    manager: ManagerDep,
) -> RegenerateMediaResponse:
    """Generate or regenerate a Nano Banana 3 image or Google Omni 1.2 Flash video."""
    try:
        return await manager.regenerate_media(thread_id, body)
    except Exception as exc:
        _raise_http(exc)
        raise


@api_router.post("/campaigns/{thread_id}/review", response_model=CampaignDetail)
async def review_campaign(
    thread_id: str,
    body: ReviewRequest,
    manager: ManagerDep,
) -> CampaignDetail:
    """Approve, request revision, or reject a draft via server-signed HMAC resume."""
    try:
        return await manager.submit_review(thread_id, body)
    except Exception as exc:
        _raise_http(exc)
        raise


def _render_hmac_confirm_page(
    *,
    thread_id: str,
    decision: str,
    key: str,
    token: str,
) -> HTMLResponse:
    """Render a minimal, escaped, script-free HTML confirmation form submitting POST."""
    action_label = "Approve Campaign" if decision == "approve" else "Reject Campaign"
    safe_tid = html.escape(thread_id, quote=True)
    safe_action_url = html.escape(
        f"/api/campaigns/{quote(thread_id, safe='')}/{decision}",
        quote=True,
    )
    safe_key = html.escape(key, quote=True)
    safe_token = html.escape(token, quote=True)
    body = (
        "<!doctype html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '  <meta charset="utf-8">\n'
        f"  <title>Confirm {action_label} — openxagent</title>\n"
        "</head>\n"
        "<body>\n"
        f"  <h1>Confirm {action_label}</h1>\n"
        f"  <p>Campaign: <code>{safe_tid}</code></p>\n"
        "  <p>Click below to submit this review decision. Visiting this page alone "
        "does not modify campaign state.</p>\n"
        f'  <form method="post" action="{safe_action_url}">\n'
        f'    <input type="hidden" name="key" value="{safe_key}">\n'
        f'    <input type="hidden" name="token" value="{safe_token}">\n'
        f'    <button type="submit">{action_label}</button>\n'
        "  </form>\n"
        "</body>\n"
        "</html>\n"
    )
    return HTMLResponse(
        content=body,
        status_code=HTTPStatus.OK,
        headers={"Cache-Control": "private, no-store"},
    )


async def _extract_hmac_post_params(
    request: Request,
    key: str | None,
    token: str | None,
) -> tuple[str, str]:
    """Read ``key`` and ``token`` from query params or form-encoded POST body."""
    resolved_key = (key or "").strip()
    resolved_token = (token or "").strip()
    if not (resolved_key and resolved_token):
        content_type = request.headers.get("content-type", "").lower()
        if "application/x-www-form-urlencoded" in content_type or (
            "multipart/form-data" in content_type
        ):
            form = await request.form()
            if not resolved_key:
                raw_k = form.get("key")
                if isinstance(raw_k, str):
                    resolved_key = raw_k.strip()
            if not resolved_token:
                raw_t = form.get("token")
                if isinstance(raw_t, str):
                    resolved_token = raw_t.strip()
    if not resolved_key or not resolved_token:
        raise HTTPException(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            detail="Both 'key' and 'token' are required",
        )
    return resolved_key, resolved_token


@api_router.get("/campaigns/{thread_id}/approve", response_class=HTMLResponse)
async def approve_campaign_hmac_confirm(
    thread_id: str,
    key: KeyQuery,
    token: TokenQuery,
    manager: ManagerDep,
) -> HTMLResponse:
    """Validate an HMAC approval link and render a POST confirmation form (no GET mutation)."""
    try:
        await manager.verify_hmac_link(thread_id, "approve", key, token)
    except Exception as exc:
        _raise_http(exc)
        raise
    return _render_hmac_confirm_page(
        thread_id=thread_id,
        decision="approve",
        key=key,
        token=token,
    )


@api_router.post("/campaigns/{thread_id}/approve", response_model=HmacDecisionResponse)
async def approve_campaign_hmac(
    thread_id: str,
    request: Request,
    manager: ManagerDep,
    key: Annotated[str | None, Query(min_length=1)] = None,
    token: Annotated[str | None, Query(min_length=1)] = None,
) -> HmacDecisionResponse:
    """Verify an HMAC approval token and resume the campaign's human checkpoint."""
    resolved_key, resolved_token = await _extract_hmac_post_params(request, key, token)
    try:
        return await manager.handle_hmac_decision(
            thread_id,
            "approve",
            resolved_key,
            resolved_token,
        )
    except Exception as exc:
        _raise_http(exc)
        raise


@api_router.get("/campaigns/{thread_id}/reject", response_class=HTMLResponse)
async def reject_campaign_hmac_confirm(
    thread_id: str,
    key: KeyQuery,
    token: TokenQuery,
    manager: ManagerDep,
) -> HTMLResponse:
    """Validate an HMAC rejection link and render a POST confirmation form (no GET mutation)."""
    try:
        await manager.verify_hmac_link(thread_id, "reject", key, token)
    except Exception as exc:
        _raise_http(exc)
        raise
    return _render_hmac_confirm_page(
        thread_id=thread_id,
        decision="reject",
        key=key,
        token=token,
    )


@api_router.post("/campaigns/{thread_id}/reject", response_model=HmacDecisionResponse)
async def reject_campaign_hmac(
    thread_id: str,
    request: Request,
    manager: ManagerDep,
    key: Annotated[str | None, Query(min_length=1)] = None,
    token: Annotated[str | None, Query(min_length=1)] = None,
) -> HmacDecisionResponse:
    """Verify an HMAC rejection token and resume the campaign's human checkpoint."""
    resolved_key, resolved_token = await _extract_hmac_post_params(request, key, token)
    try:
        return await manager.handle_hmac_decision(
            thread_id,
            "reject",
            resolved_key,
            resolved_token,
        )
    except Exception as exc:
        _raise_http(exc)
        raise


@api_router.post("/campaigns/{thread_id}/publish", response_model=CampaignDetail)
async def publish_campaign(
    thread_id: str,
    body: PublishCampaignRequest,
    manager: ManagerDep,
) -> CampaignDetail:
    """Run X Dry-Run verification or Live X publish after safety & approval gates."""
    try:
        return await manager.publish_campaign(thread_id, body)
    except Exception as exc:
        _raise_http(exc)
        raise


@api_router.delete("/campaigns/{thread_id}", response_model=DeleteCampaignResponse)
async def delete_campaign(
    thread_id: str,
    manager: ManagerDep,
) -> DeleteCampaignResponse:
    """Delete a campaign record and cancel any running background task."""
    try:
        return await manager.delete_campaign(thread_id)
    except Exception as exc:
        _raise_http(exc)
        raise


# ---------------------------------------------------------------------------
# Safe Media Serving with HTTP Range Support (for PNG/WebP/SVG/MP4)
# ---------------------------------------------------------------------------


def _resolve_safe_media_path(drafts_dir: Path, kind: str, filename: str) -> Path:
    """Resolve and strictly confine a media file path within ``drafts/{subdir}``."""
    subdir = _MEDIA_KIND_MAP.get(kind.lower())
    if subdir is None:
        raise HTTPException(
            status_code=HTTPStatus.BAD_REQUEST,
            detail="Invalid media kind; expected 'images' or 'videos'",
        )

    if (
        not filename
        or "/" in filename
        or "\\" in filename
        or ".." in filename
        or "\x00" in filename
        or filename.startswith(".")
        or Path(filename).name != filename
    ):
        raise HTTPException(
            status_code=HTTPStatus.BAD_REQUEST,
            detail="Invalid media filename",
        )

    if Path(filename).suffix.lower() not in _ALLOWED_MEDIA_EXTENSIONS:
        raise HTTPException(
            status_code=HTTPStatus.BAD_REQUEST,
            detail="Unsupported media file extension",
        )

    allowed_root = (drafts_dir / subdir).resolve()
    candidate = (allowed_root / filename).resolve()
    if not candidate.is_relative_to(allowed_root) or candidate == allowed_root:
        raise HTTPException(
            status_code=HTTPStatus.BAD_REQUEST,
            detail="Path traversal rejected",
        )
    if not candidate.exists() or not candidate.is_file():
        raise HTTPException(
            status_code=HTTPStatus.NOT_FOUND,
            detail="Media file not found",
        )
    return candidate


def _parse_byte_range(range_header: str, file_size: int) -> tuple[int, int] | None:
    """Parse a single HTTP ``Range: bytes=...`` header into inclusive ``(start, end)``."""
    header = range_header.strip()
    if not header.lower().startswith("bytes="):
        return None
    spec = header[6:].split(",", maxsplit=1)[0].strip()
    if "-" not in spec:
        return None
    start_str, end_str = spec.split("-", maxsplit=1)
    if not start_str and not end_str:
        return None
    if not start_str:
        suffix = int(end_str)
        if suffix <= 0:
            return None
        start = max(0, file_size - suffix)
        end = file_size - 1
    else:
        start = int(start_str)
        end = int(end_str) if end_str else file_size - 1
        end = min(end, file_size - 1)
    if start < 0 or start >= file_size or end < start:
        return None
    return start, end


def _iter_file_slice(path: Path, start: int, end: int) -> Iterator[bytes]:
    """Stream bytes ``[start, end]`` inclusive from ``path`` in bounded chunks."""
    remaining = end - start + 1
    with path.open("rb") as handle:
        handle.seek(start)
        while remaining > 0:
            chunk = handle.read(min(_STREAM_CHUNK_BYTES, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


def _detect_mime_type(path: Path) -> str:
    """Return an explicit safe MIME type for a media file."""
    suffix = path.suffix.lower()
    if suffix in _MIME_OVERRIDES:
        return _MIME_OVERRIDES[suffix]
    guessed, _ = mimetypes.guess_type(path.name)
    return guessed or "application/octet-stream"


@api_router.get("/media/{kind}/{filename:path}")
def serve_media(
    kind: str,
    filename: str,
    request: Request,
    manager: ManagerDep,
) -> Response:
    """Serve generated image/video media with path-traversal guards and HTTP Range support."""
    media_path = _resolve_safe_media_path(manager.drafts_dir, kind, filename)
    file_size = media_path.stat().st_size
    mime_type = _detect_mime_type(media_path)

    base_headers: dict[str, str] = {
        "Accept-Ranges": "bytes",
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    }
    if mime_type == "image/svg+xml":
        base_headers["Content-Security-Policy"] = "sandbox"

    range_header = request.headers.get("range")
    if range_header and file_size > 0:
        try:
            byte_range = _parse_byte_range(range_header, file_size)
        except ValueError:
            byte_range = None
        if byte_range is None:
            return Response(
                status_code=HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE,
                headers={"Content-Range": f"bytes */{file_size}", **base_headers},
            )
        start, end = byte_range
        content_length = end - start + 1
        return StreamingResponse(
            _iter_file_slice(media_path, start, end),
            status_code=HTTPStatus.PARTIAL_CONTENT,
            media_type=mime_type,
            headers={
                "Content-Range": f"bytes {start}-{end}/{file_size}",
                "Content-Length": str(content_length),
                **base_headers,
            },
        )

    if file_size == 0:
        return Response(
            content=b"",
            status_code=HTTPStatus.OK,
            media_type=mime_type,
            headers={"Content-Length": "0", **base_headers},
        )

    return StreamingResponse(
        _iter_file_slice(media_path, 0, file_size - 1),
        status_code=HTTPStatus.OK,
        media_type=mime_type,
        headers={"Content-Length": str(file_size), **base_headers},
    )


# ---------------------------------------------------------------------------
# WebSocket Live Pipeline Stream
# ---------------------------------------------------------------------------


def is_origin_allowed(
    origin: str,
    *,
    host: str,
    scheme: str,
    allowed_origins: frozenset[str],
) -> bool:
    """Return True iff *origin* is in *allowed_origins* or strictly same-origin with *host*."""
    norm_origin = origin.rstrip("/").lower()
    if norm_origin in allowed_origins:
        return True
    clean_host = host.strip().lower()
    if not clean_host:
        return False
    http_scheme = "https" if scheme.lower() in {"https", "wss"} else "http"
    return norm_origin == f"{http_scheme}://{clean_host}"


def _extract_ws_bearer_token(websocket: WebSocket) -> str:
    """Extract an API bearer token from WebSocket query string or Authorization header."""
    query_token = (websocket.query_params.get("token") or "").strip()
    if query_token:
        return query_token
    auth = (websocket.headers.get("authorization") or "").strip()
    if len(auth) > 7 and auth[:7].lower() == "bearer ":  # noqa: PLR2004
        return auth[7:].strip()
    return ""


async def _authorize_ws_handshake(websocket: WebSocket, thread_id: str) -> bool:
    """Validate WebSocket Origin (CSWSH) and optional API token before accepting."""
    origin = (websocket.headers.get("origin") or "").strip()
    allowed_origins: frozenset[str] = getattr(
        websocket.app.state,
        "cors_origins",
        _DEFAULT_ALLOWED_WS_ORIGINS,
    )
    ws_host = (websocket.headers.get("host") or "").strip()
    ws_scheme = str(websocket.scope.get("scheme", "ws"))
    if origin and not is_origin_allowed(
        origin,
        host=ws_host,
        scheme=ws_scheme,
        allowed_origins=allowed_origins,
    ):
        logger.warning("ws_origin_rejected", origin=origin, thread_id=thread_id)
        await websocket.close(code=_WS_CLOSE_POLICY_VIOLATION, reason="Origin not allowed")
        return False

    expected_token = str(getattr(websocket.app.state, "studio_api_token", "") or "").strip()
    if expected_token:
        supplied_token = _extract_ws_bearer_token(websocket)
        if not supplied_token or not hmac.compare_digest(supplied_token, expected_token):
            logger.warning("ws_auth_rejected", thread_id=thread_id)
            await websocket.close(code=_WS_CLOSE_POLICY_VIOLATION, reason="Unauthorized")
            return False
    return True


@api_router.websocket("/campaigns/{thread_id}/stream")
async def stream_campaign(websocket: WebSocket, thread_id: str) -> None:
    """Stream live JSON pipeline events (``node_start``, ``interrupt``, ``done``, etc.)."""
    if not await _authorize_ws_handshake(websocket, thread_id):
        return

    await websocket.accept()
    manager: CampaignManager = websocket.app.state.campaign_manager

    try:
        campaign = await manager.get_campaign(thread_id)
        queue = manager.subscribe(thread_id)
    except CampaignNotFoundError as exc:
        await websocket.send_json(
            PipelineEventItem(
                type="error",
                message=str(exc),
                error=str(exc),
                data={"error": str(exc), "message": str(exc)},
                timestamp=utc_now_iso(),
            ).model_dump(mode="json")
        )
        await websocket.close(code=_WS_CLOSE_NOT_FOUND)
        return

    try:
        # Send immediate current-state snapshot so reconnecting clients catch up instantaneously.
        snapshot_event = PipelineEventItem(
            type="snapshot",
            node=campaign.active_node,
            message=f"Connected (status={campaign.status})",
            timestamp=utc_now_iso(),
            data={
                "status": campaign.status,
                "active_node": campaign.active_node,
                "last_completed_node": campaign.last_completed_node,
                "resumable": campaign.resumable,
                "x_search_degraded": campaign.x_search_degraded,
                "live_thinking": campaign.live_thinking,
                "activity_log": [item.model_dump(mode="json") for item in campaign.activity_log],
                "cost": campaign.cost.model_dump(mode="json"),
                "cost_usd": campaign.cost.total_usd,
            },
        )
        await websocket.send_json(snapshot_event.model_dump(mode="json"))

        async def _send_events() -> None:
            while True:
                event = await queue.get()
                await websocket.send_json(event.model_dump(mode="json"))

        async def _watch_disconnect() -> None:
            while True:
                message = await websocket.receive()
                if message.get("type") == "websocket.disconnect":
                    return

        send_task = asyncio.create_task(_send_events())
        recv_task = asyncio.create_task(_watch_disconnect())
        try:
            done, pending = await asyncio.wait(
                {send_task, recv_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in pending:
                task.cancel()
                with suppress(asyncio.CancelledError, Exception):
                    await task
            for task in done:
                with suppress(WebSocketDisconnect, asyncio.CancelledError):
                    task.result()
        finally:
            for task in (send_task, recv_task):
                if not task.done():
                    task.cancel()
                    with suppress(asyncio.CancelledError, Exception):
                        await task
    except WebSocketDisconnect:
        return
    finally:
        manager.unsubscribe(thread_id, queue)
