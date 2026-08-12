from __future__ import annotations

from contextlib import asynccontextmanager
import logging
from urllib.parse import urlsplit, urlunsplit

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.middleware.upload_guard import UploadGuardMiddleware
from app.middleware.audit import AuditMiddleware
from app.api.v1 import api_router
from app.core.config import get_settings
from app.core.production_checks import validate_production_settings
from app.core.errors import install_error_handlers
from app.registries import discover_all

logger = logging.getLogger(__name__)


async def _check_database() -> dict[str, str]:
    try:
        from app.db.session import session_scope
        async with session_scope() as db:
            await db.execute(text("SELECT 1"))
        return {"status": "ok", "detail": "SELECT 1 succeeded"}
    except Exception as exc:
        return {"status": "error", "detail": f"{type(exc).__name__}: {exc}"}


async def _check_http(name: str, url: str, path: str = "", fallback_path: str | None = None) -> dict[str, str]:
    target = f"{url.rstrip('/')}{path}"
    try:
        async with httpx.AsyncClient(timeout=2) as client:
            response = await client.get(target)
            if response.status_code < 500 and response.status_code != 404:
                return {"status": "ok", "detail": target}
            if fallback_path and response.status_code == 404:
                fallback_target = f"{url.rstrip('/')}{fallback_path}"
                fallback_response = await client.get(fallback_target)
                if fallback_response.status_code < 500:
                    return {"status": "ok", "detail": fallback_target}
        return {"status": "error", "detail": f"{target} returned {response.status_code}"}
    except Exception as exc:
        return {"status": "error", "detail": f"{name}: {type(exc).__name__}: {exc}"}


def _mask_url(url: str) -> str:
    parts = urlsplit(url)
    if not parts.password:
        return url
    username = parts.username or ""
    host = parts.hostname or ""
    port = f":{parts.port}" if parts.port else ""
    auth = f"{username}:***@" if username else "***@"
    return urlunsplit((parts.scheme, f"{auth}{host}{port}", parts.path, parts.query, parts.fragment))


async def _check_redis(redis_url: str) -> dict[str, str]:
    try:
        import redis.asyncio as redis
    except Exception:
        return {"status": "skipped", "detail": "redis package is not installed"}
    try:
        client = redis.from_url(redis_url)
        await client.ping()
        await client.aclose()
        return {"status": "ok", "detail": _mask_url(redis_url)}
    except Exception as exc:
        return {"status": "error", "detail": f"{type(exc).__name__}: {exc}"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    discover_all()
    from app.db.session import ensure_tables
    await ensure_tables()
    # Auto-seed admin user if missing
    try:
        from app.services.auth_service import ensure_admin
        await ensure_admin()
    except Exception:
        logger.exception("Failed to ensure admin user")
        if get_settings().app_env == "production":
            raise
    # Auto-seed default knowledge bases when explicitly enabled
    if get_settings().seed_demo_data:
        try:
            from sqlalchemy import select as _sa_select
            from app.models.user import User as _User
            from app.services.seed import seed_knowledge_bases
            from app.db.session import session_scope as _seed_session
            async with _seed_session() as _seed_db:
                result = await _seed_db.execute(
                    _sa_select(_User).where(_User.username == "admin")
                )
                admin = result.scalar()
                if admin:
                    await seed_knowledge_bases(_seed_db, str(admin.id))
        except Exception:
            logger.exception("Failed to seed demo knowledge bases")
            if get_settings().app_env == "production":
                raise
    from app.services.document_job_service import (
        start_document_job_runner,
        stop_document_job_runner,
    )
    from app.services.document_pipeline import (
        start_document_pipeline_resources,
        stop_document_pipeline_resources,
    )

    await start_document_pipeline_resources()
    try:
        await start_document_job_runner()
        try:
            yield
        finally:
            await stop_document_job_runner()
    finally:
        from app.services.rag_components import reset_rag_components

        reset_rag_components()
        await stop_document_pipeline_resources()


def create_app() -> FastAPI:
    settings = get_settings()
    validate_production_settings(settings)
    app = FastAPI(title=settings.app_name, lifespan=lifespan)

    origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.add_middleware(UploadGuardMiddleware)
    app.add_middleware(AuditMiddleware)

    install_error_handlers(app)

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.get("/health/dependencies")
    async def health_deps():
        s = get_settings()
        dependencies = {
            "database": await _check_database(),
            "redis": await _check_redis(s.redis_url),
            "qdrant": await _check_http("qdrant", s.qdrant_url, "/collections"),
            "llm": await _check_http("llm", s.vllm_llm_base_url, "/v1/models", fallback_path="/health"),
            "embedding": await _check_http("embedding", s.vllm_embedding_base_url, "/v1/models", fallback_path="/health"),
            "reranker": await _check_http("reranker", s.vllm_reranker_base_url, "/v1/models", fallback_path="/health"),
        }
        status_value = "ok" if all(
            item["status"] in {"ok", "skipped"} for item in dependencies.values()
        ) else "degraded"
        return {"status": status_value, "dependencies": dependencies}

    app.include_router(api_router, prefix=settings.api_v1_prefix)
    return app


app = create_app()
