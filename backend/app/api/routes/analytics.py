"""Analytics endpoints."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query

from ...analytics import engine as E
from ...api.route_class import SanitizingRoute
from ...schemas.models import FilterParams
from ...services.datasets import DatasetNotFound, resolve_dataset

router = APIRouter(prefix="/analytics", tags=["analytics"], route_class=SanitizingRoute)


def filter_params(
    window: Annotated[int | None, Query(ge=1, le=3650)] = 90,
    start: str | None = None,
    end: str | None = None,
    region: str | None = None,
    country: str | None = None,
    category: str | None = None,
    product: str | None = None,
    segment: str | None = None,
    channel: str | None = None,
    dataset_id: str | None = None,
) -> tuple[FilterParams, str | None]:
    return (
        FilterParams(
            window=window,
            start=start,
            end=end,
            region=region,
            country=country,
            category=category,
            product=product,
            segment=segment,
            channel=channel,
        ),
        dataset_id,
    )


FilterDep = Annotated[tuple[FilterParams, str | None], Depends(filter_params)]


def _prepare(params: FilterParams, dataset_id: str | None):
    """Resolve dataset -> filtered frame -> current/previous period slices."""
    try:
        ds_id, df = resolve_dataset(dataset_id)
    except DatasetNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    filters = params.as_filters()
    filtered = E.apply_filters(df, filters)
    period, prev_period = E.resolve_period(filtered, params.window, filters)
    current = E.slice_period(filtered, period)
    previous = E.slice_period(filtered, prev_period)
    return ds_id, df, filtered, current, previous, period, prev_period


@router.get("/overview")
def overview(dep: FilterDep) -> dict[str, Any]:
    params, dataset_id = dep
    ds_id, _df, _filtered, current, previous, period, prev_period = _prepare(params, dataset_id)

    return {
        "dataset_id": ds_id,
        "period": period.as_dict(),
        "previous_period": prev_period.as_dict(),
        "kpis": E.kpi_block(current, previous, period),
        "revenue_performance": E.revenue_performance(current, previous, period),
        "drivers": {
            name: E.contribution_drivers(current, previous, name, top=3) for name in ("region", "segment", "product")
        },
        "breakdowns": {
            "region": E.breakdown(current, "region", previous, limit=8),
            "category": E.breakdown(current, "category", previous, limit=8),
            "channel": E.breakdown(current, "channel", previous, limit=8),
        },
        "funnel": E.sales_funnel(current),
        "totals": E.core_metrics(current),
        "previous_totals": E.core_metrics(previous),
        "has_data": not current.empty,
        "row_count": len(current),
    }


@router.get("/sales")
def sales(dep: FilterDep) -> dict[str, Any]:
    params, dataset_id = dep
    ds_id, _df, _filtered, current, previous, period, _prev = _prepare(params, dataset_id)
    freq = E.choose_granularity(period)
    totals, prev_totals = E.core_metrics(current), E.core_metrics(previous)

    return {
        "dataset_id": ds_id,
        "period": period.as_dict(),
        "metrics": {
            "revenue": totals["revenue"],
            "orders": totals["orders"],
            "units": totals["units"],
            "aov": totals["aov"],
            "profit": totals["profit"],
            "margin_pct": totals["margin_pct"],
            "growth_pct": E._safe_pct_change(totals["revenue"], prev_totals["revenue"]),
            "customers": totals["customers"],
        },
        "previous_metrics": prev_totals,
        "trend": E.timeseries(current, freq=freq, period_end=period.end),
        "granularity": {"D": "daily", "W": "weekly", "M": "monthly"}[freq],
        "by_category": E.breakdown(current, "category", previous),
        "by_region": E.breakdown(current, "region", previous),
        "by_channel": E.breakdown(current, "channel", previous),
        "by_country": E.breakdown(current, "country", previous, limit=10),
        "by_product": E.breakdown(current, "product", previous, limit=10),
        "by_segment": E.breakdown(current, "segment", previous),
        "has_data": not current.empty,
    }


@router.get("/customers")
def customers(dep: FilterDep) -> dict[str, Any]:
    params, dataset_id = dep
    ds_id, _df, filtered, current, previous, period, _prev = _prepare(params, dataset_id)
    data = E.customer_analytics(filtered, current, previous)
    return {"dataset_id": ds_id, "period": period.as_dict(), **data, "has_data": not current.empty}


@router.get("/products")
def products(dep: FilterDep) -> dict[str, Any]:
    params, dataset_id = dep
    ds_id, _df, _filtered, current, previous, period, _prev = _prepare(params, dataset_id)
    data = E.product_analytics(current, previous)
    return {"dataset_id": ds_id, "period": period.as_dict(), **data, "has_data": not current.empty}


@router.get("/filters")
def filters(dataset_id: str | None = None) -> dict[str, Any]:
    """Available filter values + date bounds for the active dataset."""
    try:
        ds_id, df = resolve_dataset(dataset_id)
    except DatasetNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"dataset_id": ds_id, "options": E.dimension_options(df), "date_bounds": E.date_bounds(df)}
