"""Anomaly detection on revenue time series.

Two complementary, genuinely-computed signals:

* **Rolling z-score** - deviation from a trailing mean/std. Interpretable and
  gives each point a severity we can explain in plain language.
* **Isolation Forest** - multivariate outlier detection over engineered
  features (level, day-over-day change, deviation from the weekly profile),
  catching anomalies a univariate rule would miss.

A point is reported when either method flags it; the `methods` field states
which ones did, so nothing is presented as more certain than it is.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

MIN_POINTS = 21


def _drop_partial_tail(series: pd.Series, rule: str, data_end: pd.Timestamp) -> pd.Series:
    """Remove a trailing bucket that the data only partially covers.

    Resampling to W/M creates a final bucket that ends after the last observed
    date. Its total is mechanically low and would be flagged as a false "drop",
    so it is excluded from anomaly detection.
    """
    if series.empty or rule == "D":
        return series
    last = series.index[-1]
    # End of the bucket that starts at `last`: step one period forward, back a day.
    period_end = (last + pd.tseries.frequencies.to_offset(rule)) - pd.Timedelta(days=1)
    if period_end > data_end:
        return series.iloc[:-1]
    return series


def _rolling_z(series: pd.Series, window: int = 14, threshold: float = 2.5) -> pd.DataFrame:
    roll = series.rolling(window=window, min_periods=max(5, window // 2))
    mean, std = roll.mean().shift(1), roll.std().shift(1)
    z = (series - mean) / std.replace(0, np.nan)
    return pd.DataFrame({"value": series, "mean": mean, "std": std, "z": z, "flag": z.abs() >= threshold})


def detect(
    df: pd.DataFrame,
    freq: str = "D",
    z_threshold: float = 2.5,
    contamination: float = 0.03,
    limit: int = 25,
) -> dict[str, Any]:
    """Detect revenue anomalies. Returns points, summary and method metadata."""
    if df.empty:
        return {"points": [], "anomalies": [], "summary": {"total": 0}, "methods": [], "available": False}

    rule = {"D": "D", "W": "W-MON", "M": "MS"}.get(freq, "D")
    data_end = pd.Timestamp(df["order_date"].max()).normalize()
    series = df.set_index("order_date")["revenue"].resample(rule).sum().fillna(0.0)
    series = _drop_partial_tail(series, rule, data_end)
    if len(series) < MIN_POINTS:
        return {
            "points": [],
            "anomalies": [],
            "available": False,
            "summary": {"total": 0},
            "methods": [],
            "note": f"At least {MIN_POINTS} periods are required for anomaly detection; {len(series)} available.",
        }

    z_df = _rolling_z(series, window=min(14, max(5, len(series) // 4)), threshold=z_threshold)

    # Isolation Forest over engineered features.
    frame = pd.DataFrame({"value": series})
    frame["pct_change"] = series.pct_change().replace([np.inf, -np.inf], 0).fillna(0)
    frame["dow"] = series.index.dayofweek
    dow_mean = frame.groupby("dow")["value"].transform("mean")
    frame["dow_dev"] = (frame["value"] - dow_mean) / dow_mean.replace(0, np.nan)
    frame = frame.replace([np.inf, -np.inf], np.nan).fillna(0.0)

    features = frame[["value", "pct_change", "dow_dev"]].to_numpy(dtype=float)
    iso = IsolationForest(
        n_estimators=200,
        contamination=min(0.2, max(0.005, contamination)),
        random_state=42,
        n_jobs=1,
    )
    iso_pred = iso.fit_predict(features)
    iso_score = -iso.score_samples(features)  # higher = more anomalous

    anomalies: list[dict[str, Any]] = []
    for i, (ts, value) in enumerate(series.items()):
        z = z_df["z"].iloc[i]
        expected = z_df["mean"].iloc[i]
        by_z = bool(z_df["flag"].iloc[i]) and np.isfinite(z)
        by_iso = iso_pred[i] == -1
        if not (by_z or by_iso):
            continue
        methods = ([f"rolling_z(|z|>={z_threshold})"] if by_z else []) + (["isolation_forest"] if by_iso else [])
        direction = (
            "spike" if (np.isfinite(z) and z > 0) or (not np.isfinite(z) and value > float(series.mean())) else "drop"
        )
        deviation_pct = (
            round(float((value - expected) / expected * 100), 1)
            if expected and np.isfinite(expected) and abs(expected) > 1e-9
            else None
        )
        severity_score = float(abs(z)) if np.isfinite(z) else float(iso_score[i] * 4)
        severity = "high" if severity_score >= 3.5 else "medium" if severity_score >= 2.5 else "low"
        anomalies.append(
            {
                "date": ts.date().isoformat(),
                "value": round(float(value), 2),
                "expected": round(float(expected), 2) if np.isfinite(expected) else None,
                "deviation_pct": deviation_pct,
                "z_score": round(float(z), 2) if np.isfinite(z) else None,
                "iso_score": round(float(iso_score[i]), 4),
                "direction": direction,
                "severity": severity,
                "methods": methods,
                "confirmed_by_both": by_z and by_iso,
            }
        )

    anomalies.sort(key=lambda a: a["date"], reverse=True)
    trimmed = anomalies[:limit]
    points = [
        {
            "date": ts.date().isoformat(),
            "value": round(float(v), 2),
            "expected": round(float(z_df["mean"].iloc[i]), 2) if np.isfinite(z_df["mean"].iloc[i]) else None,
        }
        for i, (ts, v) in enumerate(series.items())
    ]
    return {
        "available": True,
        "points": points[-180:],
        "anomalies": trimmed,
        "summary": {
            "total": len(anomalies),
            "spikes": sum(1 for a in anomalies if a["direction"] == "spike"),
            "drops": sum(1 for a in anomalies if a["direction"] == "drop"),
            "high_severity": sum(1 for a in anomalies if a["severity"] == "high"),
            "confirmed_by_both": sum(1 for a in anomalies if a["confirmed_by_both"]),
            "periods_analysed": len(series),
        },
        "methods": [
            {
                "name": "Rolling z-score",
                "detail": f"Flags points more than {z_threshold} trailing standard deviations from the rolling mean.",
            },
            {
                "name": "Isolation Forest",
                "detail": f"Unsupervised outlier detection (200 trees, contamination={min(0.2, max(0.005, contamination))}) over level, day-over-day change and weekday deviation.",
            },
        ],
        "granularity": {"D": "daily", "W": "weekly", "M": "monthly"}[freq],
    }


def entity_anomalies(
    df: pd.DataFrame, dimension: str = "product_name", top_n: int = 6, z_threshold: float = 2.5
) -> list[dict[str, Any]]:
    """Per-entity weekly anomalies for the largest entities (e.g. products)."""
    if df.empty or dimension not in df.columns:
        return []
    data_end = pd.Timestamp(df["order_date"].max()).normalize()
    top = df.groupby(dimension)["revenue"].sum().nlargest(top_n).index
    out: list[dict[str, Any]] = []
    for name in top:
        sub = df[df[dimension] == name]
        series = sub.set_index("order_date")["revenue"].resample("W-MON").sum()
        series = _drop_partial_tail(series, "W-MON", data_end)
        if len(series) < 8:
            continue
        z_df = _rolling_z(series, window=6, threshold=z_threshold)
        flagged = z_df[z_df["flag"]]
        if flagged.empty:
            continue
        last = flagged.iloc[-1]
        idx = flagged.index[-1]
        expected = float(last["mean"]) if np.isfinite(last["mean"]) else None
        out.append(
            {
                "entity": str(name),
                "dimension": dimension,
                "date": idx.date().isoformat(),
                "value": round(float(last["value"]), 2),
                "expected": round(expected, 2) if expected else None,
                "deviation_pct": round((float(last["value"]) - expected) / expected * 100, 1) if expected else None,
                "z_score": round(float(last["z"]), 2),
                "direction": "spike" if last["z"] > 0 else "drop",
            }
        )
    out.sort(key=lambda a: abs(a["z_score"]), reverse=True)
    return out
