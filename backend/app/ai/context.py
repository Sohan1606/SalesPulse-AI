"""Analytics context builder.

The single structured object the reasoning layer is allowed to reason over.
Building it separately from the reasoner is what makes the assistant *grounded*:
every statement it makes must cite a value that exists in this context, and the
same context can later be serialised into an LLM prompt without changing any
downstream code.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from ..analytics import engine as E
from ..ml import anomalies as A
from ..ml.forecasting import forecast_revenue


@dataclass
class AnalyticsContext:
    """Everything the reasoning layer knows. Nothing else is available to it."""

    period: dict[str, str]
    previous_period: dict[str, str]
    totals: dict[str, Any]
    previous_totals: dict[str, Any]
    deltas: dict[str, Any]
    dimensions: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    drivers: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    anomalies: dict[str, Any] = field(default_factory=dict)
    entity_anomalies: list[dict[str, Any]] = field(default_factory=list)
    customers: dict[str, Any] = field(default_factory=dict)
    products: dict[str, Any] = field(default_factory=dict)
    funnel: dict[str, Any] = field(default_factory=dict)
    forecast: dict[str, Any] = field(default_factory=dict)
    dataset: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "period": self.period,
            "previous_period": self.previous_period,
            "totals": self.totals,
            "previous_totals": self.previous_totals,
            "deltas": self.deltas,
            "dimensions": self.dimensions,
            "drivers": self.drivers,
            "anomalies": self.anomalies,
            "entity_anomalies": self.entity_anomalies,
            "customers": self.customers,
            "products": self.products,
            "funnel": self.funnel,
            "forecast": self.forecast,
            "dataset": self.dataset,
        }


def build_context(
    df: pd.DataFrame,
    window: int | None = 90,
    filters: dict[str, Any] | None = None,
    include_forecast: bool = True,
) -> AnalyticsContext:
    filtered = E.apply_filters(df, filters)
    period, prev_period = E.resolve_period(filtered, window, filters)
    current = E.slice_period(filtered, period)
    previous = E.slice_period(filtered, prev_period)

    totals = E.core_metrics(current)
    prev_totals = E.core_metrics(previous)
    deltas = {
        key: E._safe_pct_change(float(totals.get(key, 0) or 0), float(prev_totals.get(key, 0) or 0))
        for key in ("revenue", "orders", "units", "aov", "customers", "profit", "margin_pct")
    }
    deltas["revenue_abs"] = round(float(totals["revenue"]) - float(prev_totals["revenue"]), 2)

    dimensions = {
        name: E.breakdown(current, name, previous, limit=12)
        for name in ("region", "category", "segment", "channel", "product")
    }
    drivers = {
        name: E.contribution_drivers(current, previous, name, top=4)
        for name in ("region", "category", "segment", "product", "channel")
    }

    anomaly_freq = "D" if period.days <= 120 else "W"
    anomaly_block = A.detect(current, freq=anomaly_freq)
    ent_anomalies = A.entity_anomalies(filtered, "product_name")

    customers = E.customer_analytics(filtered, current, previous)
    products = E.product_analytics(current, previous)
    funnel = E.sales_funnel(current)

    forecast_block: dict[str, Any] = {}
    if include_forecast and not filtered.empty:
        fc = forecast_revenue(filtered, horizon=30)
        if fc.forecast:
            projected = sum(p["value"] for p in fc.forecast)
            recent = filtered[filtered["order_date"] > filtered["order_date"].max() - pd.Timedelta(days=30)]
            recent_total = float(recent["revenue"].sum())
            forecast_block = {
                "model": fc.model,
                "horizon_days": fc.horizon,
                "projected_revenue": round(projected, 2),
                "last_30d_revenue": round(recent_total, 2),
                "expected_change_pct": E._safe_pct_change(projected, recent_total),
                "metrics": fc.metrics,
                "is_baseline": fc.is_baseline,
                "drivers": fc.drivers,
            }

    dataset_info = {
        "rows": len(filtered),
        "date_range": E.date_bounds(filtered),
        "has_profit": "profit" in filtered.columns,
        "filters_applied": {k: v for k, v in (filters or {}).items() if v not in (None, "", "all")},
        "window_days": period.days,
    }

    return AnalyticsContext(
        period=period.as_dict(),
        previous_period=prev_period.as_dict(),
        totals=totals,
        previous_totals=prev_totals,
        deltas=deltas,
        dimensions=dimensions,
        drivers=drivers,
        anomalies=anomaly_block,
        entity_anomalies=ent_anomalies,
        customers=customers,
        products=products,
        funnel=funnel,
        forecast=forecast_block,
        dataset=dataset_info,
    )
