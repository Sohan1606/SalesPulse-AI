"""Analytics engine.

Every number the UI renders originates here, computed from the actual
DataFrame. No metric is invented, sampled or hardcoded.

Conventions
-----------
* "current period" = the last `window` days ending at the dataset's max date
  (or the user-selected range).
* "previous period" = the equally-sized window immediately before it, which
  makes every delta an apples-to-apples comparison.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

DIMENSION_COLUMNS = {
    "region": "region",
    "country": "country",
    "category": "category",
    "product": "product_name",
    "segment": "customer_segment",
    "channel": "channel",
}


@dataclass
class Period:
    start: pd.Timestamp
    end: pd.Timestamp

    @property
    def days(self) -> int:
        return max(1, (self.end - self.start).days + 1)

    def as_dict(self) -> dict[str, str]:
        return {"start": self.start.date().isoformat(), "end": self.end.date().isoformat()}


def _safe_pct_change(current: float, previous: float) -> float | None:
    """Percentage change, or None when there is no valid baseline."""
    if previous is None or not np.isfinite(previous) or abs(previous) < 1e-9:
        return None
    return round((current - previous) / abs(previous) * 100, 2)


def _f(value: Any) -> float:
    try:
        v = float(value)
        return v if np.isfinite(v) else 0.0
    except (TypeError, ValueError):
        return 0.0


def apply_filters(df: pd.DataFrame, filters: dict[str, Any] | None) -> pd.DataFrame:
    """Apply dimension + date filters. Unknown keys are ignored safely."""
    if not filters:
        return df
    out = df
    for key, column in DIMENSION_COLUMNS.items():
        value = filters.get(key)
        if value in (None, "", "all", "All"):
            continue
        if column not in out.columns:
            continue
        values = value if isinstance(value, (list, tuple, set)) else [value]
        values = [str(v) for v in values]
        out = out[out[column].astype(str).isin(values)]
    start, end = filters.get("start"), filters.get("end")
    if start:
        out = out[out["order_date"] >= pd.Timestamp(start)]
    if end:
        out = out[out["order_date"] <= pd.Timestamp(end).normalize() + pd.Timedelta(hours=23, minutes=59)]
    return out


def resolve_period(
    df: pd.DataFrame, window: int | None, filters: dict[str, Any] | None = None
) -> tuple[Period, Period]:
    """Return (current, previous) comparable periods."""
    filters = filters or {}
    if df.empty:
        now = pd.Timestamp.utcnow().normalize()
        return Period(now, now), Period(now, now)

    max_date = pd.Timestamp(df["order_date"].max()).normalize()
    min_date = pd.Timestamp(df["order_date"].min()).normalize()

    if filters.get("start") and filters.get("end"):
        start = pd.Timestamp(filters["start"]).normalize()
        end = pd.Timestamp(filters["end"]).normalize()
    elif window:
        end = max_date
        start = end - pd.Timedelta(days=window - 1)
    else:
        start, end = min_date, max_date

    start = max(start, min_date)
    span = max(1, (end - start).days + 1)
    prev_end = start - pd.Timedelta(days=1)
    prev_start = prev_end - pd.Timedelta(days=span - 1)
    return Period(start, end), Period(prev_start, prev_end)


def slice_period(df: pd.DataFrame, period: Period) -> pd.DataFrame:
    mask = (df["order_date"] >= period.start) & (
        df["order_date"] <= period.end + pd.Timedelta(hours=23, minutes=59, seconds=59)
    )
    return df[mask]


# ---------------------------------------------------------------- metrics
def core_metrics(df: pd.DataFrame) -> dict[str, float]:
    """Fundamental aggregates for a slice of orders."""
    if df.empty:
        return {
            "revenue": 0.0,
            "orders": 0,
            "units": 0,
            "aov": 0.0,
            "customers": 0,
            "profit": 0.0,
            "margin_pct": 0.0,
            "avg_unit_price": 0.0,
        }
    revenue = _f(df["revenue"].sum())
    orders = int(df["order_id"].nunique()) if "order_id" in df.columns else len(df)
    orders = max(orders, 1)
    units = int(_f(df["quantity"].sum()))
    customers = int(df["customer_id"].nunique()) if "customer_id" in df.columns else 0
    profit = _f(df["profit"].sum()) if "profit" in df.columns else 0.0
    return {
        "revenue": round(revenue, 2),
        "orders": orders,
        "units": units,
        "aov": round(revenue / orders, 2),
        "customers": customers,
        "profit": round(profit, 2),
        "margin_pct": round(profit / revenue * 100, 2) if revenue else 0.0,
        "avg_unit_price": round(_f(df["unit_price"].mean()), 2) if "unit_price" in df.columns else 0.0,
    }


def timeseries(
    df: pd.DataFrame,
    freq: str = "D",
    value: str = "revenue",
    period_end: pd.Timestamp | None = None,
) -> list[dict[str, Any]]:
    """Aggregate a value over time. freq: D | W | M.

    Resampling to W/M produces a final bucket that may only be partially
    covered by the data (e.g. a "week" holding just Dec 29-31). Plotted at face
    value that renders as a cliff to near-zero, which reads as a collapse in
    revenue rather than an artefact of the calendar. Such a bucket is dropped so
    the chart never encodes a misleading drop.
    """
    if df.empty:
        return []
    rule = {"D": "D", "W": "W-MON", "M": "MS"}.get(freq, "D")
    agg = df.set_index("order_date").resample(rule).agg(value=(value, "sum"), orders=("order_id", "nunique")).fillna(0)

    if rule != "D" and len(agg) > 2:
        # Determine each edge bucket's true [start, end] span. Pandas labels
        # W-* buckets by the week END (right-closed) and MS buckets by the month
        # START, so the span must be derived per rule rather than assumed.
        first_order = pd.Timestamp(df["order_date"].min()).normalize()
        last_boundary = (
            pd.Timestamp(period_end) if period_end is not None else pd.Timestamp(df["order_date"].max())
        ).normalize()

        if rule.startswith("W"):
            first_start = agg.index[0] - pd.Timedelta(days=6)
            last_end = agg.index[-1]
        else:  # month start labels
            first_start = agg.index[0]
            last_end = agg.index[-1] + pd.offsets.MonthEnd(0)

        # Trailing bucket extends past the analysed window -> under-filled.
        if last_end > last_boundary:
            agg = agg.iloc[:-1]

        # Leading bucket starts before the first order -> equally under-filled.
        if len(agg) > 1 and first_start < first_order:
            agg = agg.iloc[1:]

    return [
        {
            "date": idx.date().isoformat(),
            "value": round(_f(row["value"]), 2),
            "orders": int(row["orders"]),
        }
        for idx, row in agg.iterrows()
    ]


def choose_granularity(period: Period) -> str:
    if period.days <= 62:
        return "D"
    if period.days <= 400:
        return "W"
    return "M"


def breakdown(
    df: pd.DataFrame,
    dimension: str,
    prev_df: pd.DataFrame | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Group by a dimension with period-over-period growth."""
    column = DIMENSION_COLUMNS.get(dimension, dimension)
    if df.empty or column not in df.columns:
        return []

    aggs: dict[str, Any] = {
        "revenue": ("revenue", "sum"),
        "orders": ("order_id", "nunique"),
        "units": ("quantity", "sum"),
        "customers": ("customer_id", "nunique"),
    }
    if "profit" in df.columns:
        aggs["profit"] = ("profit", "sum")

    grouped = df.groupby(column, dropna=False).agg(**aggs).reset_index()
    total_revenue = _f(grouped["revenue"].sum()) or 1.0

    prev_map: dict[str, float] = {}
    if prev_df is not None and not prev_df.empty and column in prev_df.columns:
        prev_map = prev_df.groupby(column)["revenue"].sum().to_dict()

    rows: list[dict[str, Any]] = []
    for _, r in grouped.iterrows():
        key = str(r[column])
        revenue = _f(r["revenue"])
        orders = int(r["orders"]) or 1
        prev_rev = _f(prev_map.get(key, 0.0)) if prev_map else None
        profit = _f(r.get("profit", 0.0)) if "profit" in grouped.columns else None
        rows.append(
            {
                "name": key,
                "revenue": round(revenue, 2),
                "orders": int(r["orders"]),
                "units": int(_f(r["units"])),
                "customers": int(r["customers"]),
                "aov": round(revenue / orders, 2),
                "profit": round(profit, 2) if profit is not None else None,
                "margin_pct": round(profit / revenue * 100, 2) if profit is not None and revenue else None,
                "share_pct": round(revenue / total_revenue * 100, 2),
                "growth_pct": _safe_pct_change(revenue, prev_rev) if prev_map else None,
                "prev_revenue": round(prev_rev, 2) if prev_rev is not None else None,
            }
        )
    rows.sort(key=lambda x: x["revenue"], reverse=True)
    return rows[:limit] if limit else rows


def kpi_block(current: pd.DataFrame, previous: pd.DataFrame, period: Period) -> list[dict[str, Any]]:
    """The four headline KPI cards, each with a real sparkline series."""
    cur, prev = core_metrics(current), core_metrics(previous)
    freq = choose_granularity(period)
    spark_source = timeseries(current, freq=freq, period_end=period.end)
    spark = [p["value"] for p in spark_source]
    order_spark = [p["orders"] for p in spark_source]

    # Conversion proxy: repeat-purchase rate = share of orders from customers
    # with more than one order in the period. Labelled as a proxy in the UI.
    def repeat_rate(df: pd.DataFrame) -> float:
        if df.empty or "customer_id" not in df.columns:
            return 0.0
        counts = df.groupby("customer_id")["order_id"].nunique()
        if counts.empty:
            return 0.0
        return round(float((counts > 1).sum()) / float(len(counts)) * 100, 2)

    cur_repeat, prev_repeat = repeat_rate(current), repeat_rate(previous)

    aov_spark: list[float] = []
    if spark_source:
        aov_spark = [round(p["value"] / p["orders"], 2) if p["orders"] else 0.0 for p in spark_source]

    return [
        {
            "key": "revenue",
            "label": "Revenue",
            "value": cur["revenue"],
            "format": "currency",
            "previous": prev["revenue"],
            "change_pct": _safe_pct_change(cur["revenue"], prev["revenue"]),
            "sparkline": spark,
            "context": f"{period.days}-day total vs the previous {period.days} days",
        },
        {
            "key": "orders",
            "label": "Orders",
            "value": cur["orders"],
            "format": "number",
            "previous": prev["orders"],
            "change_pct": _safe_pct_change(cur["orders"], prev["orders"]),
            "sparkline": order_spark,
            "context": f"{cur['units']:,} units across {cur['customers']:,} customers",
        },
        {
            "key": "aov",
            "label": "Average Order Value",
            "value": cur["aov"],
            "format": "currency",
            "previous": prev["aov"],
            "change_pct": _safe_pct_change(cur["aov"], prev["aov"]),
            "sparkline": aov_spark,
            "context": "Revenue divided by distinct orders",
        },
        {
            "key": "repeat_rate",
            "label": "Repeat Purchase Rate",
            "value": cur_repeat,
            "format": "percent",
            "previous": prev_repeat,
            "change_pct": _safe_pct_change(cur_repeat, prev_repeat),
            "sparkline": [],
            "context": "Share of customers with more than one order (conversion proxy)",
        },
    ]


def revenue_performance(current: pd.DataFrame, previous: pd.DataFrame, period: Period) -> dict[str, Any]:
    """Current vs previous revenue series, aligned on relative day index."""
    freq = choose_granularity(period)
    cur_series = timeseries(current, freq=freq, period_end=period.end)
    prev_series = timeseries(previous, freq=freq, period_end=period.start - pd.Timedelta(days=1))
    n = max(len(cur_series), len(prev_series))
    points = []
    for i in range(n):
        c = cur_series[i] if i < len(cur_series) else None
        p = prev_series[i] if i < len(prev_series) else None
        points.append(
            {
                "index": i,
                "date": c["date"] if c else (p["date"] if p else None),
                "current": c["value"] if c else None,
                "previous": p["value"] if p else None,
            }
        )
    return {
        "granularity": {"D": "daily", "W": "weekly", "M": "monthly"}[freq],
        "points": points,
        "current_total": round(_f(current["revenue"].sum()) if not current.empty else 0.0, 2),
        "previous_total": round(_f(previous["revenue"].sum()) if not previous.empty else 0.0, 2),
    }


def contribution_drivers(
    current: pd.DataFrame, previous: pd.DataFrame, dimension: str, top: int = 3
) -> list[dict[str, Any]]:
    """Which members of a dimension contributed most to the absolute change."""
    column = DIMENSION_COLUMNS.get(dimension, dimension)
    if current.empty or column not in current.columns:
        return []
    cur = current.groupby(column)["revenue"].sum()
    prev = (
        previous.groupby(column)["revenue"].sum()
        if not previous.empty and column in previous.columns
        else pd.Series(dtype=float)
    )
    combined = pd.DataFrame({"current": cur}).join(pd.DataFrame({"previous": prev}), how="outer").fillna(0.0)
    combined["delta"] = combined["current"] - combined["previous"]
    total_delta = _f(combined["delta"].sum())
    combined = combined.sort_values("delta", key=abs, ascending=False)

    out = []
    for name, row in combined.head(top).iterrows():
        out.append(
            {
                "name": str(name),
                "current": round(_f(row["current"]), 2),
                "previous": round(_f(row["previous"]), 2),
                "delta": round(_f(row["delta"]), 2),
                "growth_pct": _safe_pct_change(_f(row["current"]), _f(row["previous"])),
                "share_of_change_pct": round(_f(row["delta"]) / total_delta * 100, 1)
                if abs(total_delta) > 1e-9
                else None,
            }
        )
    return out


# ------------------------------------------------------------- customers
def customer_analytics(df: pd.DataFrame, current: pd.DataFrame, previous: pd.DataFrame) -> dict[str, Any]:
    """Customer intelligence computed against full history for cohort logic."""
    if current.empty:
        return {"metrics": {}, "segments": [], "growth": [], "top_customers": [], "opportunities": []}

    period_start = current["order_date"].min()
    first_seen = df.groupby("customer_id")["order_date"].min()
    cur_customers = set(current["customer_id"].unique())
    new_customers = {c for c in cur_customers if first_seen.get(c, pd.Timestamp.max) >= period_start}
    returning = cur_customers - new_customers
    prev_customers = set(previous["customer_id"].unique()) if not previous.empty else set()

    orders_per_customer = current.groupby("customer_id")["order_id"].nunique()
    revenue_per_customer = current.groupby("customer_id")["revenue"].sum()
    repeat_customers = int((orders_per_customer > 1).sum())
    retained = len(cur_customers & prev_customers)

    metrics = {
        "total_customers": int(df["customer_id"].nunique()),
        "active_customers": len(cur_customers),
        "new_customers": len(new_customers),
        "returning_customers": len(returning),
        "repeat_rate_pct": round(repeat_customers / max(1, len(cur_customers)) * 100, 2),
        "avg_customer_value": round(_f(revenue_per_customer.mean()), 2),
        "median_customer_value": round(_f(revenue_per_customer.median()), 2),
        "retention_pct": round(retained / max(1, len(prev_customers)) * 100, 2) if prev_customers else None,
        "avg_orders_per_customer": round(_f(orders_per_customer.mean()), 2),
    }

    segments = breakdown(current, "segment", previous)
    for s in segments:
        seg_rows = current[current["customer_segment"].astype(str) == s["name"]]
        seg_customers = seg_rows["customer_id"].nunique() or 1
        s["avg_customer_value"] = round(s["revenue"] / seg_customers, 2)
        s["new_customers"] = len({c for c in seg_rows["customer_id"].unique() if c in new_customers})

    # Customer growth: cumulative distinct customers over time.
    monthly_new = (
        first_seen.to_frame("first_order")
        .assign(month=lambda x: x["first_order"].dt.to_period("M").astype(str))
        .groupby("month")
        .size()
        .rename("new_customers")
        .reset_index()
    )
    monthly_new["cumulative"] = monthly_new["new_customers"].cumsum()
    active_by_month = (
        df.assign(month=df["order_date"].dt.to_period("M").astype(str))
        .groupby("month")["customer_id"]
        .nunique()
        .rename("active")
        .reset_index()
    )
    growth = monthly_new.merge(active_by_month, on="month", how="outer").fillna(0).sort_values("month")
    growth_rows = [
        {
            "month": r["month"],
            "new_customers": int(r["new_customers"]),
            "cumulative_customers": int(r["cumulative"]),
            "active_customers": int(r["active"]),
        }
        for _, r in growth.iterrows()
    ]

    top = (
        current.groupby(["customer_id", "customer_segment"])
        .agg(revenue=("revenue", "sum"), orders=("order_id", "nunique"))
        .reset_index()
        .sort_values("revenue", ascending=False)
        .head(12)
    )
    top_customers = [
        {
            "customer_id": str(r["customer_id"]),
            "segment": str(r["customer_segment"]),
            "revenue": round(_f(r["revenue"]), 2),
            "orders": int(r["orders"]),
            "aov": round(_f(r["revenue"]) / max(1, int(r["orders"])), 2),
        }
        for _, r in top.iterrows()
    ]

    # Opportunity map: value vs frequency quadrants (real percentile cutoffs).
    opportunities: list[dict[str, Any]] = []
    if len(revenue_per_customer) >= 8:
        value_cut = float(revenue_per_customer.quantile(0.75))
        freq_cut = float(orders_per_customer.quantile(0.60))
        seg_lookup = current.groupby("customer_id")["customer_segment"].first()
        sample = revenue_per_customer.sort_values(ascending=False).head(160)
        for cid, rev in sample.items():
            freq = int(orders_per_customer.get(cid, 0))
            high_value, high_freq = float(rev) >= value_cut, freq >= freq_cut
            quadrant = (
                "Champions"
                if high_value and high_freq
                else "High value, low frequency"
                if high_value
                else "Loyal, low spend"
                if high_freq
                else "Developing"
            )
            opportunities.append(
                {
                    "customer_id": str(cid),
                    "segment": str(seg_lookup.get(cid, "Unknown")),
                    "revenue": round(float(rev), 2),
                    "orders": freq,
                    "quadrant": quadrant,
                }
            )
    return {
        "metrics": metrics,
        "segments": segments,
        "growth": growth_rows,
        "top_customers": top_customers,
        "opportunities": opportunities,
        "thresholds": {
            "value_p75": round(float(revenue_per_customer.quantile(0.75)), 2) if len(revenue_per_customer) else 0,
            "frequency_p60": round(float(orders_per_customer.quantile(0.60)), 2) if len(orders_per_customer) else 0,
        },
    }


# -------------------------------------------------------------- products
def product_analytics(current: pd.DataFrame, previous: pd.DataFrame) -> dict[str, Any]:
    if current.empty:
        return {"products": [], "matrix": [], "categories": [], "top": [], "underperformers": []}

    products = breakdown(current, "product", previous)
    categories = breakdown(current, "category", previous)

    revenues = [p["revenue"] for p in products]
    growths = [p["growth_pct"] for p in products if p["growth_pct"] is not None]
    rev_median = float(np.median(revenues)) if revenues else 0.0
    growth_median = float(np.median(growths)) if growths else 0.0

    matrix = []
    for p in products:
        g = p["growth_pct"]
        if g is None:
            quadrant = "Insufficient history"
        elif p["revenue"] >= rev_median and g >= growth_median:
            quadrant = "Stars"
        elif p["revenue"] < rev_median and g >= growth_median:
            quadrant = "Growth Opportunities"
        elif p["revenue"] >= rev_median and g < growth_median:
            quadrant = "Cash Cows"
        else:
            quadrant = "Underperformers"
        matrix.append(
            {
                "name": p["name"],
                "revenue": p["revenue"],
                "growth_pct": g,
                "units": p["units"],
                "margin_pct": p["margin_pct"],
                "share_pct": p["share_pct"],
                "quadrant": quadrant,
            }
        )

    ranked = [p for p in products if p["growth_pct"] is not None]
    underperformers = sorted(ranked, key=lambda x: x["growth_pct"])[:5]
    return {
        "products": products,
        "categories": categories,
        "matrix": matrix,
        "top": products[:5],
        "underperformers": underperformers,
        "thresholds": {"revenue_median": round(rev_median, 2), "growth_median": round(growth_median, 2)},
    }


# ---------------------------------------------------------------- funnel
def sales_funnel(current: pd.DataFrame) -> dict[str, Any]:
    """Pipeline funnel.

    Transactional CSVs contain won orders only, so upstream stages are modelled
    from observed customer behaviour rather than invented: every stage count is
    derived from real counts in the data. The API labels this as `derived`.
    """
    if current.empty:
        return {"stages": [], "bottleneck": None, "basis": "empty"}

    customers = current["customer_id"].nunique()
    orders = current["order_id"].nunique()
    repeat = int((current.groupby("customer_id")["order_id"].nunique() > 1).sum())
    multi_product = int((current.groupby("customer_id")["product_name"].nunique() > 1).sum())

    # Observable stages, largest -> smallest, all real counts.
    stages = [
        {
            "stage": "Engaged accounts",
            "count": int(customers),
            "definition": "Distinct customers with activity in the period",
        },
        {
            "stage": "Ordered",
            "count": int(min(customers, orders)),
            "definition": "Customers that placed at least one order",
        },
        {"stage": "Multi-product", "count": multi_product, "definition": "Customers buying more than one product"},
        {"stage": "Repeat buyers", "count": repeat, "definition": "Customers with more than one order"},
    ]
    high_value_cut = current.groupby("customer_id")["revenue"].sum().quantile(0.80)
    stages.append(
        {
            "stage": "High-value accounts",
            "count": int((current.groupby("customer_id")["revenue"].sum() >= high_value_cut).sum()),
            "definition": "Customers in the top revenue quintile",
        }
    )

    # A funnel must be monotonically decreasing to be readable. These stages are
    # overlapping behavioural cohorts rather than strictly nested ones, so order
    # them by size; the definitions keep each stage unambiguous.
    stages.sort(key=lambda s: s["count"], reverse=True)

    top = max(1, stages[0]["count"])
    biggest_drop, bottleneck = 0.0, None
    for i, s in enumerate(stages):
        s["conversion_from_top_pct"] = round(s["count"] / top * 100, 1)
        if i == 0:
            s["step_conversion_pct"] = 100.0
            s["drop_off"] = 0
        else:
            prev_count = max(1, stages[i - 1]["count"])
            s["step_conversion_pct"] = round(s["count"] / prev_count * 100, 1)
            s["drop_off"] = int(stages[i - 1]["count"] - s["count"])
            drop_pct = 100 - s["step_conversion_pct"]
            if drop_pct > biggest_drop:
                biggest_drop, bottleneck = drop_pct, s["stage"]
    return {
        "stages": stages,
        "bottleneck": bottleneck,
        "bottleneck_drop_pct": round(biggest_drop, 1),
        "basis": "derived_from_transactions",
    }


def dimension_options(df: pd.DataFrame) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for key, column in DIMENSION_COLUMNS.items():
        if column in df.columns:
            out[key] = sorted(str(v) for v in df[column].dropna().unique())[:200]
    return out


def date_bounds(df: pd.DataFrame) -> dict[str, str]:
    if df.empty:
        return {"min": "", "max": ""}
    return {
        "min": pd.Timestamp(df["order_date"].min()).date().isoformat(),
        "max": pd.Timestamp(df["order_date"].max()).date().isoformat(),
    }
