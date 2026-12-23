"""FastAPI application factory serving the pred17ator API and React Studio SPA."""

from contextlib import asynccontextmanager
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import unquote

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse

from pred17ator.settings import get_settings, resolve_data_path
from pred17ator.web.manager import CampaignManager, ModelCatalogProtocol
from pred17ator.web.routes import api_router

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

_DEFAULT_STATIC_DIR = Path(__file__).resolve().parent / "static"
_DEFAULT_CORS_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
]
_PLACEHOLDER_HTML = """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>pred17ator X Studio</title></head>
<body style="font-family:system-ui,sans-serif;background:#09090b;color:#fafafa;padding:2rem;">
  <h1>pred17ator X Studio API</h1>
  <p>Frontend bundle not built yet. Run <code>npm run build</code> in
  <code>frontend/</code> to populate <code>src/pred17ator/web/static/</code>.</p>
  <p><a href="/api/health" style="color:#1d9bf0;">/api/health</a> ·
     <a href="/api/providers/models" style="color:#1d9bf0;">/api/providers/models</a> ·
     <a href="/docs" style="color:#1d9bf0;">/docs</a></p>
</body>
</html>
"""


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
) -> FastAPI:
    """Create and configure the pred17ator FastAPI application.

    Args:
        manager: Optional pre-configured ``CampaignManager`` (supports full offline
            dependency injection for tests). Defaults to a durable SQLite-backed
            manager wired from ``Settings`` under ``data/``.
        catalog_service: Optional ``ModelCatalogService`` (or compatible protocol)
            injected for deterministic offline tests of ``GET /api/providers/models``.
        static_dir: Directory containing the built React SPA assets (defaults to
            ``src/pred17ator/web/static/``).
        cors_origins: Allowed CORS origins (defaults to localhost Vite + Uvicorn).

    Returns:
        Configured ``FastAPI`` ASGI application ready for Uvicorn or ``TestClient``.
    """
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

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        await campaign_manager.startup()
        try:
            yield
        finally:
            await campaign_manager.shutdown()

    app = FastAPI(
        title="pred17ator X Studio",
        version="0.2.0",
        description=(
            "X-only multi-agent content studio powered by Gemini 4 Neon, "
            "Nano Banana 3, and Google Omni 1.2 Flash across OpenRouter and Direct Gemini API."
        ),
        lifespan=lifespan,
    )
    app.state.campaign_manager = campaign_manager

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins if cors_origins is not None else _DEFAULT_CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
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
