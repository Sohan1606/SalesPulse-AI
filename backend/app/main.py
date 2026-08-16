"""SalesPulse AI - FastAPI application entrypoint."""

from __future__ import annotations

import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from .api.routes import analytics, data, intelligence, mlops, system
from .core.config import settings
from .core.logging import configure_logging, get_logger, metrics
from .core.serialization import to_jsonable
from .services.datasets import ensure_demo_dataset
from .services.store import init_db

configure_logging()
log = get_logger("salespulse")

FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    for warning in settings.config_warnings():
        log.warning("configuration", extra={"extra_fields": {"warning": warning}})
    ds = ensure_demo_dataset()
    log.info(
        "startup complete",
        extra={
            "extra_fields": {"demo_dataset": ds, "environment": settings.environment, "version": settings.app_version}
        },
    )
    yield
    log.info("shutdown")


class SafeJSONResponse(JSONResponse):
    """Normalises numpy/pandas scalars before encoding, app-wide."""

    def render(self, content: Any) -> bytes:
        return super().render(to_jsonable(content))


app = FastAPI(
    default_response_class=SafeJSONResponse,
    title="SalesPulse AI API",
    description=(
        "Cloud sales intelligence platform: analytics, forecasting, anomaly detection, "
        "grounded AI insights and decision support."
    ),
    version=settings.app_version,
    lifespan=lifespan,
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
    redoc_url=None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",")] if settings.cors_origins != "*" else ["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def timing_middleware(request: Request, call_next):
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        duration = (time.perf_counter() - started) * 1000
        metrics.record(request.url.path, 500, duration)
        raise
    duration = (time.perf_counter() - started) * 1000
    if request.url.path.startswith("/api"):
        metrics.record(request.url.path, response.status_code, duration)
        response.headers["X-Response-Time-ms"] = f"{duration:.2f}"
    return response


# ----------------------------------------------------------- error handling
@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    if not request.url.path.startswith("/api"):
        raise exc
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": _title_for(exc.status_code),
            "detail": str(exc.detail),
            "code": f"http_{exc.status_code}",
        },
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    first = exc.errors()[0] if exc.errors() else {}
    field = ".".join(str(p) for p in first.get("loc", [])[1:]) or "request"
    return JSONResponse(
        status_code=422,
        content={
            "error": "Invalid request",
            "detail": f"{field}: {first.get('msg', 'failed validation')}",
            "code": "validation_error",
        },
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    """Never leak stack traces to the client; log them server-side instead."""
    log.exception("unhandled error", extra={"extra_fields": {"path": request.url.path}})
    return JSONResponse(
        status_code=500,
        content={
            "error": "Something went wrong",
            "detail": "The request could not be completed. Please retry, and check the server logs if it persists.",
            "code": "internal_error",
        },
    )


def _title_for(status: int) -> str:
    return {
        400: "Bad request",
        404: "Not found",
        409: "Conflict",
        413: "File too large",
        415: "Unsupported file type",
        422: "Could not process this dataset",
        503: "Service unavailable",
    }.get(status, "Request failed")


# ------------------------------------------------------------------ routes
api_prefix = "/api/v1"
app.include_router(system.router, prefix=api_prefix)
app.include_router(data.router, prefix=api_prefix)
app.include_router(analytics.router, prefix=api_prefix)
app.include_router(intelligence.router, prefix=api_prefix)
app.include_router(mlops.router, prefix=api_prefix)


@app.get("/api/v1", tags=["system"])
def api_root():
    return {
        "name": settings.app_name,
        "version": settings.app_version,
        "docs": "/api/docs",
        "endpoints": [
            "GET  /api/v1/health",
            "GET  /api/v1/monitoring",
            "POST /api/v1/data/upload",
            "POST /api/v1/data/demo",
            "GET  /api/v1/data/datasets",
            "GET  /api/v1/data/quality",
            "GET  /api/v1/data/preview",
            "GET  /api/v1/data/export",
            "GET  /api/v1/analytics/overview",
            "GET  /api/v1/analytics/sales",
            "GET  /api/v1/analytics/customers",
            "GET  /api/v1/analytics/products",
            "GET  /api/v1/analytics/filters",
            "GET  /api/v1/forecast",
            "GET  /api/v1/anomalies",
            "GET  /api/v1/insights",
            "GET  /api/v1/decisions",
            "POST /api/v1/assistant/ask",
            "GET  /api/v1/model/status",
            "GET  /api/v1/model/metrics",
            "POST /api/v1/model/retrain",
        ],
    }


# ------------------------------------------------------- static frontend
if FRONTEND_DIR.exists():
    app.mount("/js", StaticFiles(directory=FRONTEND_DIR / "js"), name="js")
    app.mount("/css", StaticFiles(directory=FRONTEND_DIR / "css"), name="css")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(FRONTEND_DIR / "index.html")

    @app.get("/favicon.svg", include_in_schema=False)
    def favicon():
        path = FRONTEND_DIR / "assets" / "favicon.svg"
        if path.exists():
            return FileResponse(path, media_type="image/svg+xml")
        return JSONResponse(status_code=404, content={"detail": "not found"})

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa_fallback(full_path: str):
        """Client-side routing: serve the shell for non-API paths."""
        if full_path.startswith("api/"):
            return JSONResponse(
                status_code=404,
                content={"error": "Not found", "detail": f"No API route /{full_path}", "code": "http_404"},
            )
        return FileResponse(FRONTEND_DIR / "index.html")
