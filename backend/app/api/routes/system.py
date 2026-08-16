"""Health and monitoring endpoints."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter
from sqlalchemy import text

from ...api.route_class import SanitizingRoute
from ...core.config import settings
from ...core.logging import metrics
from ...services.store import _engine, store

router = APIRouter(tags=["system"], route_class=SanitizingRoute)
STARTED_AT = time.time()


def _check_database() -> dict[str, Any]:
    started = time.time()
    try:
        with _engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {
            "status": "healthy",
            "latency_ms": round((time.time() - started) * 1000, 2),
            "engine": _engine.dialect.name,
        }
    except Exception as exc:
        return {"status": "unhealthy", "error": type(exc).__name__, "engine": _engine.dialect.name}


def _check_analytics() -> dict[str, Any]:
    active = store.active_id
    if not active:
        return {"status": "idle", "detail": "No dataset loaded"}
    df = store.get(active)
    if df is None:
        return {"status": "degraded", "detail": "Active dataset could not be loaded"}
    return {"status": "healthy", "detail": f"{len(df):,} rows ready", "dataset_id": active}


@router.get("/health")
def health() -> dict[str, Any]:
    db = _check_database()
    analytics = _check_analytics()
    rec = store.get_record(store.active_id) if store.active_id else None

    components = {
        "api": {"status": "healthy", "detail": f"v{settings.app_version}"},
        "database": db,
        "analytics_engine": analytics,
        "ml_service": {
            "status": "ready" if analytics["status"] == "healthy" else "idle",
            "detail": "Models train on demand and are cached per data version",
        },
        "data_pipeline": {
            "status": "healthy" if rec else "idle",
            "detail": f"Last dataset: {rec.name} ({rec.rows:,} rows)" if rec else "No dataset processed",
            "last_run": rec.created_at.isoformat() if rec and rec.created_at else None,
            "quality_score": rec.quality_score if rec else None,
        },
    }
    unhealthy = [k for k, v in components.items() if v.get("status") == "unhealthy"]
    return {
        "status": "degraded" if unhealthy else "healthy",
        "version": settings.app_version,
        "environment": settings.environment,
        "components": components,
        "metrics": {**metrics.snapshot(), "uptime_seconds": round(time.time() - STARTED_AT, 1)},
        "timestamp": datetime.now(UTC).isoformat(),
    }


@router.get("/monitoring")
def monitoring() -> dict[str, Any]:
    snapshot = metrics.snapshot()
    rec = store.get_record(store.active_id) if store.active_id else None
    return {
        "api": snapshot,
        "database": _check_database(),
        "analytics": _check_analytics(),
        "data": {
            "active_dataset": rec.name if rec else None,
            "rows": rec.rows if rec else 0,
            "quality_score": rec.quality_score if rec else None,
            "data_version": rec.data_version if rec else None,
            "last_processed": rec.created_at.isoformat() if rec and rec.created_at else None,
        },
        "datasets_registered": len(store.list_datasets()),
        "uptime_seconds": round(time.time() - STARTED_AT, 1),
        "timestamp": datetime.now(UTC).isoformat(),
    }
