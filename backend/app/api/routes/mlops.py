"""Model registry, evaluation metrics, explainability and system health."""

from __future__ import annotations

import threading
import time
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from ...api.route_class import SanitizingRoute
from ...core.logging import get_logger
from ...ml.forecasting import forecast_revenue
from ...ml.models import (
    METRIC_GLOSSARY,
    persist_model,
    train_high_value_classifier,
    train_order_value_regressor,
)
from ...services.datasets import DatasetNotFound, resolve_dataset
from ...services.store import ModelRecord, get_session, store

log = get_logger(__name__)
router = APIRouter(prefix="/model", tags=["mlops"], route_class=SanitizingRoute)

# Training is CPU-bound and takes seconds; cache per (dataset, data_version)
# so the MLOps page is fast and models are only retrained when data changes.
_cache: dict[str, dict[str, Any]] = {}
_lock = threading.Lock()
_training: set[str] = set()


def _train_all(dataset_id: str, df, data_version: str) -> dict[str, Any]:
    started = time.time()
    models: list[dict[str, Any]] = []

    clf = train_high_value_classifier(df, data_version)
    if clf:
        persist_model(dataset_id, clf, data_version)
        models.append(clf.as_dict())

    reg = train_order_value_regressor(df, data_version)
    if reg:
        persist_model(dataset_id, reg, data_version)
        models.append(reg.as_dict())

    fc = forecast_revenue(df, 30)
    forecast_entry = {
        "id": f"fc-{data_version[:6]}",
        "name": "Revenue Forecaster",
        "task": "forecasting",
        "algorithm": fc.model,
        "version": "1.0.0",
        "metrics": fc.metrics,
        "feature_importance": [
            {"feature": d["feature"], "label": d["feature"], "importance_pct": d["importance_pct"]} for d in fc.drivers
        ],
        "params": {"horizon": fc.horizon, "selection": "rolling-origin backtest (lowest RMSE)"},
        "train_rows": len(df),
        "test_rows": fc.metrics.get("test_points", 0),
        "trained_at": datetime.now(UTC).isoformat(),
        "status": "ready" if fc.forecast else "insufficient_data",
        "notes": fc.notes,
        "target_definition": "Daily total revenue",
        "candidates": fc.candidates,
    }
    models.append(forecast_entry)

    return {
        "models": models,
        "data_version": data_version,
        "trained_at": datetime.now(UTC).isoformat(),
        "training_seconds": round(time.time() - started, 2),
    }


def _get_or_train(dataset_id: str, df) -> dict[str, Any]:
    rec = store.get_record(dataset_id)
    data_version = rec.data_version if rec else "unknown"
    key = f"{dataset_id}:{data_version}"
    with _lock:
        cached = _cache.get(key)
    if cached:
        return cached
    result = _train_all(dataset_id, df, data_version)
    with _lock:
        _cache[key] = result
    return result


@router.get("/status")
def status(dataset_id: str | None = None) -> dict[str, Any]:
    """Lightweight status; does not trigger training."""
    try:
        ds_id, _df = resolve_dataset(dataset_id)
    except DatasetNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    rec = store.get_record(ds_id)
    data_version = rec.data_version if rec else "unknown"
    key = f"{ds_id}:{data_version}"
    with _lock:
        trained = key in _cache
    with get_session() as s:
        runs = (
            s.execute(
                select(ModelRecord).where(ModelRecord.dataset_id == ds_id).order_by(ModelRecord.trained_at.desc())
            )
            .scalars()
            .all()
        )
    return {
        "dataset_id": ds_id,
        "data_version": data_version,
        "models_trained": trained,
        "registry_entries": len(runs),
        "status": "ready" if trained else "not_trained",
        "pipeline": [
            {"stage": "Data version", "value": data_version, "status": "complete"},
            {"stage": "Preprocessing", "value": f"{rec.rows if rec else 0:,} rows validated", "status": "complete"},
            {
                "stage": "Training",
                "value": "Cached" if trained else "On demand",
                "status": "complete" if trained else "pending",
            },
            {
                "stage": "Evaluation",
                "value": "Time-based holdout + rolling backtest",
                "status": "complete" if trained else "pending",
            },
            {
                "stage": "Deployment",
                "value": "In-process model service",
                "status": "complete" if trained else "pending",
            },
            {"stage": "Monitoring", "value": "API metrics + data quality", "status": "complete"},
        ],
    }


@router.get("/metrics")
def model_metrics(dataset_id: str | None = None) -> dict[str, Any]:
    """Train (or return cached) models and report genuine evaluation metrics."""
    try:
        ds_id, df = resolve_dataset(dataset_id)
    except DatasetNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    try:
        result = _get_or_train(ds_id, df)
    except Exception as exc:
        log.exception("model training failed")
        raise HTTPException(
            status_code=500,
            detail="Model training could not be completed for this dataset.",
        ) from exc

    rec = store.get_record(ds_id)
    return {
        "dataset_id": ds_id,
        "dataset_name": rec.name if rec else "",
        "dataset_rows": rec.rows if rec else 0,
        **result,
        "glossary": METRIC_GLOSSARY,
        "explainability_note": (
            "Feature importance is permutation importance measured on the held-out test set: each feature is "
            "shuffled and the drop in score is recorded. This is not SHAP and is not presented as such."
        ),
        "evaluation_note": (
            "Classification and regression use a time-based 80/20 split (train on the past, test on the future). "
            "Forecasting uses rolling-origin backtesting. Random splits would leak future information."
        ),
    }


@router.post("/retrain")
def retrain(dataset_id: str | None = None) -> dict[str, Any]:
    """Force retraining - the manual trigger of the retraining loop."""
    try:
        ds_id, df = resolve_dataset(dataset_id)
    except DatasetNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    rec = store.get_record(ds_id)
    data_version = rec.data_version if rec else "unknown"
    key = f"{ds_id}:{data_version}"
    with _lock:
        if key in _training:
            raise HTTPException(status_code=409, detail="Training is already in progress for this dataset.")
        _training.add(key)
        _cache.pop(key, None)
    try:
        result = _train_all(ds_id, df, data_version)
        with _lock:
            _cache[key] = result
    except Exception as exc:
        log.exception("retrain failed")
        raise HTTPException(status_code=500, detail="Retraining failed for this dataset.") from exc
    finally:
        with _lock:
            _training.discard(key)
    return {
        "dataset_id": ds_id,
        "retrained": True,
        "models": len(result["models"]),
        "training_seconds": result["training_seconds"],
        "data_version": data_version,
    }


@router.get("/registry")
def registry() -> dict[str, Any]:
    with get_session() as s:
        runs = s.execute(select(ModelRecord).order_by(ModelRecord.trained_at.desc()).limit(50)).scalars().all()
    return {
        "entries": [
            {
                "id": r.id,
                "dataset_id": r.dataset_id,
                "name": r.name,
                "task": r.task,
                "algorithm": r.algorithm,
                "version": r.version,
                "data_version": r.data_version,
                "trained_at": r.trained_at.isoformat() if r.trained_at else None,
                "train_rows": r.train_rows,
                "metrics": r.metrics,
                "status": r.status,
            }
            for r in runs
        ]
    }
