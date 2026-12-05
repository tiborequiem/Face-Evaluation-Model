"""FastAPI application entrypoint, lifespan SQLite WAL init, CORS, and healthcheck."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import SFACE_COSINE_THRESHOLD, get_cors_origins
from app.database import get_connection, init_db
from app.routers import auth, employer, sessions


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    init_db()
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title="DMS Verified Hiring Platform API",
        version="1.0.0",
        description=(
            "Central FastAPI backend for Driver Monitoring telemetry ingestion, "
            "OpenCV SFace 128-D face verification, and read-only Employer hiring analytics."
        ),
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=get_cors_origins(),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/", tags=["health"])
    def root() -> dict[str, object]:
        return {
            "service": "DMS Verified Hiring Platform API",
            "version": "1.0.0",
            "docs": "/docs",
            "health": "/health",
            "endpoints": {
                "auth": "/api/auth",
                "sessions": "/api/sessions",
                "employer": "/api/employer/drivers",
            },
        }

    @app.get("/health", tags=["health"])
    @app.get("/api/health", tags=["health"])
    def healthcheck() -> dict[str, object]:
        with get_connection() as conn:
            conn.execute("SELECT 1").fetchone()
            journal_row = conn.execute("PRAGMA journal_mode").fetchone()
            journal_mode = str(journal_row[0]).lower() if journal_row else "unknown"
        return {
            "status": "ok",
            "database": "sqlite",
            "journal_mode": journal_mode,
            "sface_cosine_threshold": SFACE_COSINE_THRESHOLD,
        }

    app.include_router(auth.router, prefix="/api")
    app.include_router(sessions.router, prefix="/api")
    app.include_router(employer.router, prefix="/api")
    return app


app = create_app()
