import logging
import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

from alembic.script import ScriptDirectory
from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.middleware.sessions import SessionMiddleware

from app.api.addresses import router as addresses_router
from app.api.auth import router as auth_router
from app.api.cart import router as cart_router
from app.api.chat import router as chat_router
from app.api.orders import router as orders_router
from app.api.products import router as products_router
from app.api.ratings import router as ratings_router
from app.api.reports import router as reports_router
from app.api.users import router as users_router
from app.api.ws import router as ws_router
from app.assistant.provider import available, provider_session
from app.core.config import BASE_DIR, UPLOADS_DIR, settings
from app.db.base import AsyncSessionFactory, engine
from app.middleware.error_handler import ErrorHandlerMiddleware

# Configure logging
logging.basicConfig(level=settings.LOG_LEVEL)
logger = logging.getLogger("app.main")
# Ensure uploads directory exists at startup
os.makedirs(str(UPLOADS_DIR), exist_ok=True)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    # Models and cloud providers must never block the core app from booting.
    try:
        async with provider_session():
            yield
    finally:
        await engine.dispose()


app = FastAPI(
    title="GroceryGenie API",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs" if settings.ENV_MODE != "production" else None,
    redoc_url=None,
    openapi_url="/openapi.json" if settings.ENV_MODE != "production" else None,
)


# Global CORS Configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.parsed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Exception logging middleware
app.add_middleware(ErrorHandlerMiddleware)

# Session middleware for Google OAuth state
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.SESSION_SIGNING_KEY,
    https_only=settings.secure_cookies,
    max_age=600,
)

# API v1 Router Registration
app.include_router(auth_router, prefix="/api/v1")
app.include_router(addresses_router, prefix="/api/v1")
app.include_router(products_router, prefix="/api/v1")
app.include_router(cart_router, prefix="/api/v1")
app.include_router(chat_router, prefix="/api/v1")
app.include_router(orders_router, prefix="/api/v1")
app.include_router(ratings_router, prefix="/api/v1")
app.include_router(reports_router, prefix="/api/v1")
app.include_router(users_router, prefix="/api/v1")
app.include_router(ws_router, prefix="/api/v1")

# Static Files Mount for Product Image Uploads
app.mount("/uploads", StaticFiles(directory=str(UPLOADS_DIR)), name="uploads")


@app.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok", "environment": settings.ENV_MODE}


@app.get("/api/health")
@app.get("/api/v1/health")
async def api_health_check(response: Response) -> dict[str, Any]:
    try:
        async with AsyncSessionFactory() as session:
            await session.execute(text("SELECT 1"))
        db_ok = True
    except SQLAlchemyError:
        db_ok = False
        response.status_code = 503

    return {
        "status": "healthy" if db_ok else "degraded",
        "db_ok": db_ok,
        "voice_ok": settings.voice_assets_present,
        "llm_ok": available(),
    }


MIGRATION_HEADS = set(ScriptDirectory(str(BASE_DIR / "app/db/migrations")).get_heads())


@app.get("/health/ready")
async def readiness(response: Response) -> dict[str, str]:
    try:
        async with AsyncSessionFactory() as session:
            applied = set(
                await session.scalars(text("SELECT version_num FROM alembic_version"))
            )
        if applied == MIGRATION_HEADS:
            return {"status": "ready"}
    except SQLAlchemyError:
        pass
    response.status_code = 503
    return {"status": "unready"}
