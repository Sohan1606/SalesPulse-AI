"""Forecast, insights, decisions and the Falcon Analyst assistant."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query

from ...ai.context import build_context
from ...ai.decisions import build_decisions
from ...ai.insights import generate_insights
from ...ai.reasoner import SUGGESTED_PROMPTS, ask
from ...analytics import engine as E
from ...api.route_class import SanitizingRoute
from ...core.logging import get_logger
from ...ml import anomalies as A
from ...ml.forecasting import forecast_revenue
from ...schemas.models import AskRequest, AskResponse
from ...services.datasets import DatasetNotFound, resolve_dataset

log = get_logger(__name__)
router = APIRouter(tags=["intelligence"], route_class=SanitizingRoute)


def _resolve(dataset_id: str | None):
    try:
        return resolve_dataset(dataset_id)
    except DatasetNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _filters(
    region: str | None,
    category: str | None,
    segment: str | None,
    channel: str | None,
    start: str | None,
    end: str | None,
) -> dict[str, Any]:
    return {
        k: v
        for k, v in {
            "region": region,
            "category": category,
            "segment": segment,
            "channel": channel,
            "start": start,
            "end": end,
        }.items()
        if v not in (None, "", "all")
    }


@router.get("/forecast")
def forecast(
    horizon: Annotated[int, Query(ge=1, le=180)] = 30,
    dataset_id: str | None = None,
    region: str | None = None,
    category: str | None = None,
    segment: str | None = None,
    channel: str | None = None,
) -> dict[str, Any]:
    ds_id, df = _resolve(dataset_id)
    filtered = E.apply_filters(df, _filters(region, category, segment, channel, None, None))
    result = forecast_revenue(filtered, horizon)

    projected = sum(p["value"] for p in result.forecast)
    lower = sum(p["lower"] for p in result.forecast)
    upper = sum(p["upper"] for p in result.forecast)
    recent = (
        filtered[filtered["order_date"] > filtered["order_date"].max() - __import__("pandas").Timedelta(days=horizon)]
        if not filtered.empty
        else filtered
    )
    baseline = float(recent["revenue"].sum()) if not recent.empty else 0.0

    return {
        "dataset_id": ds_id,
        "model": result.model,
        "is_baseline": result.is_baseline,
        "horizon": result.horizon,
        "history": result.history,
        "forecast": result.forecast,
        "metrics": result.metrics,
        "candidates": result.candidates,
        "drivers": result.drivers,
        "notes": result.notes,
        "summary": {
            "projected_total": round(projected, 2),
            "interval_low": round(lower, 2),
            "interval_high": round(upper, 2),
            "comparable_recent_total": round(baseline, 2),
            "expected_change_pct": E._safe_pct_change(projected, baseline),
        },
        "has_data": bool(result.forecast),
    }


@router.get("/anomalies")
def anomalies(
    dataset_id: str | None = None,
    freq: Annotated[str, Query(pattern="^[DWM]$")] = "D",
    window: Annotated[int | None, Query(ge=1, le=3650)] = 180,
) -> dict[str, Any]:
    ds_id, df = _resolve(dataset_id)
    period, _ = E.resolve_period(df, window, None)
    current = E.slice_period(df, period)
    result = A.detect(current, freq=freq)
    result["entity_anomalies"] = A.entity_anomalies(current, "product_name")
    result["dataset_id"] = ds_id
    result["period"] = period.as_dict()
    return result


@router.get("/insights")
def insights(
    dataset_id: str | None = None,
    window: Annotated[int | None, Query(ge=1, le=3650)] = 90,
    region: str | None = None,
    category: str | None = None,
    segment: str | None = None,
    channel: str | None = None,
    limit: Annotated[int, Query(ge=1, le=30)] = 12,
) -> dict[str, Any]:
    ds_id, df = _resolve(dataset_id)
    ctx = build_context(df, window, _filters(region, category, segment, channel, None, None))
    items = generate_insights(ctx, limit=limit)
    return {
        "dataset_id": ds_id,
        "period": ctx.period,
        "insights": items,
        "counts": {
            "total": len(items),
            "risk": sum(1 for i in items if i["category"] == "risk"),
            "opportunity": sum(1 for i in items if i["category"] == "opportunity"),
            "anomaly": sum(1 for i in items if i["category"] == "anomaly"),
            "recommendation": sum(1 for i in items if i["category"] == "recommendation"),
        },
        "engine": "deterministic-analytics",
        "generated_at": datetime.now(UTC).isoformat(),
    }


@router.get("/decisions")
def decisions(
    dataset_id: str | None = None,
    window: Annotated[int | None, Query(ge=1, le=3650)] = 90,
    limit: Annotated[int, Query(ge=1, le=10)] = 5,
) -> dict[str, Any]:
    ds_id, df = _resolve(dataset_id)
    ctx = build_context(df, window)
    items = generate_insights(ctx, limit=12)
    return {
        "dataset_id": ds_id,
        "period": ctx.period,
        "decisions": build_decisions(items, ctx, limit=limit),
        "confidence_note": (
            "Confidence is a transparent heuristic combining evidence count, statistical strength, "
            "effect size, data volume and period coverage. It is not a model probability."
        ),
        "impact_note": (
            "Expected impact is an arithmetic scenario applied to current-period revenue under the stated "
            "assumption, not a forecast."
        ),
        "generated_at": datetime.now(UTC).isoformat(),
    }


@router.post("/assistant/ask", response_model=AskResponse)
def assistant_ask(payload: AskRequest) -> AskResponse:
    ds_id, df = _resolve(payload.dataset_id)
    ctx = build_context(df, payload.window, payload.filters or {})
    result = ask(ctx, payload.question)
    log.info("assistant question", extra={"extra_fields": {"intent": result.intent, "dataset": ds_id}})
    return AskResponse(**result.as_dict(), generated_at=datetime.now(UTC).isoformat())


@router.get("/assistant/prompts")
def assistant_prompts() -> dict[str, Any]:
    return {"prompts": SUGGESTED_PROMPTS, "engine": "deterministic-analytics"}
