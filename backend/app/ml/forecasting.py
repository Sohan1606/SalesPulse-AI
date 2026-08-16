"""Revenue forecasting.

Two honest, lightweight approaches with automatic selection by backtest:

1. `seasonal_naive_damped` - seasonal naive baseline with a damped drift term.
2. `ridge_calendar` - ridge regression on calendar features (trend, day-of-week
   and month Fourier terms). Still a *baseline* class model, not a deep
   time-series architecture, and the API labels it accordingly.

Selection is done by rolling-origin backtesting on held-out windows, so the
reported MAE/RMSE/MAPE are genuine out-of-sample numbers - never invented.
Prediction intervals come from the empirical spread of backtest residuals
rather than a distributional assumption we cannot justify.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error

MIN_DAYS_FOR_MODEL = 28
SEASON = 7  # weekly seasonality for daily sales data


def daily_series(df: pd.DataFrame) -> pd.Series:
    """Contiguous daily revenue series (missing days filled with 0)."""
    if df.empty:
        return pd.Series(dtype=float)
    s = df.set_index("order_date")["revenue"].resample("D").sum()
    return s.asfreq("D", fill_value=0.0)


def _calendar_features(index: pd.DatetimeIndex, origin: pd.Timestamp) -> np.ndarray:
    t = ((index - origin).days.to_numpy(dtype=float)).reshape(-1, 1)
    dow = index.dayofweek.to_numpy()
    doy = index.dayofyear.to_numpy(dtype=float)
    feats = [t / 30.0]
    for k in (1, 2, 3):
        feats.append(np.sin(2 * np.pi * k * dow / 7.0).reshape(-1, 1))
        feats.append(np.cos(2 * np.pi * k * dow / 7.0).reshape(-1, 1))
    for k in (1, 2):
        feats.append(np.sin(2 * np.pi * k * doy / 365.25).reshape(-1, 1))
        feats.append(np.cos(2 * np.pi * k * doy / 365.25).reshape(-1, 1))
    feats.append((index.day.to_numpy(dtype=float) / 31.0).reshape(-1, 1))
    return np.hstack(feats)


FEATURE_LABELS = [
    "Long-term trend",
    "Weekly cycle (1)",
    "Weekly cycle (1)",
    "Weekly cycle (2)",
    "Weekly cycle (2)",
    "Weekly cycle (3)",
    "Weekly cycle (3)",
    "Yearly seasonality (1)",
    "Yearly seasonality (1)",
    "Yearly seasonality (2)",
    "Yearly seasonality (2)",
    "Day of month",
]


@dataclass
class ForecastResult:
    model: str
    horizon: int
    history: list[dict[str, Any]]
    forecast: list[dict[str, Any]]
    metrics: dict[str, float]
    drivers: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    is_baseline: bool = True
    candidates: list[dict[str, Any]] = field(default_factory=list)


def _fit_ridge(y: pd.Series) -> tuple[Ridge, pd.Timestamp, float]:
    origin = y.index[0]
    X = _calendar_features(y.index, origin)
    # Model log1p(revenue) so predictions stay non-negative and multiplicative
    # seasonality is captured additively.
    target = np.log1p(y.to_numpy(dtype=float))
    model = Ridge(alpha=1.0)
    model.fit(X, target)
    return model, origin, float(np.mean(target))


def _predict_ridge(
    model: Ridge,
    origin: pd.Timestamp,
    index: pd.DatetimeIndex,
    train_end: pd.Timestamp | None = None,
    damping: float = 0.94,
) -> np.ndarray:
    """Predict with a damped trend.

    An unconstrained linear trend in log space compounds exponentially and blows
    up over long horizons. Beyond the training window the trend term is damped
    geometrically so the forecast flattens instead of exploding.
    """
    X = _calendar_features(index, origin)
    if train_end is not None:
        last_t = (train_end - origin).days / 30.0
        raw_t = X[:, 0]
        steps = np.maximum(0.0, (index - train_end).days.to_numpy(dtype=float))
        # Geometric sum of damped monthly increments beyond the training end.
        damped_extra = np.where(
            steps > 0,
            (damping * (1 - damping**steps) / (1 - damping)) / 30.0,
            0.0,
        )
        X[:, 0] = np.where(steps > 0, last_t + damped_extra, raw_t)
    return np.expm1(model.predict(X)).clip(min=0.0)


def _seasonal_naive(y: pd.Series, index: pd.DatetimeIndex) -> np.ndarray:
    """Seasonal naive with damped drift estimated from the last 8 weeks."""
    values = y.to_numpy(dtype=float)
    season = values[-SEASON:] if len(values) >= SEASON else np.array([values.mean()])
    lookback = min(len(values), SEASON * 8)
    recent = values[-lookback:]
    if lookback >= SEASON * 2:
        half = lookback // 2
        drift = (recent[half:].mean() - recent[:half].mean()) / max(1, half)
    else:
        drift = 0.0
    out = []
    for h in range(1, len(index) + 1):
        base = season[(h - 1) % len(season)]
        damped = sum(0.92**i for i in range(1, h + 1))  # damping avoids runaway trends
        out.append(max(0.0, base + drift * damped))
    return np.asarray(out)


def _backtest(y: pd.Series, horizon: int, folds: int = 3) -> dict[str, dict[str, float]]:
    """Rolling-origin evaluation. Returns real out-of-sample metrics per model."""
    results: dict[str, list[tuple[np.ndarray, np.ndarray]]] = {"ridge_calendar": [], "seasonal_naive_damped": []}
    h = max(1, min(horizon, 30))
    usable_folds = 0
    for f in range(folds, 0, -1):
        cutoff = len(y) - f * h
        if cutoff < MIN_DAYS_FOR_MODEL:
            continue
        train, test = y.iloc[:cutoff], y.iloc[cutoff : cutoff + h]
        if test.empty:
            continue
        usable_folds += 1
        try:
            model, origin, _ = _fit_ridge(train)
            results["ridge_calendar"].append(
                (test.to_numpy(dtype=float), _predict_ridge(model, origin, test.index, train.index[-1]))
            )
        except Exception:
            pass
        results["seasonal_naive_damped"].append((test.to_numpy(dtype=float), _seasonal_naive(train, test.index)))

    metrics: dict[str, dict[str, float]] = {}
    for name, folds_data in results.items():
        if not folds_data:
            continue
        actual = np.concatenate([a for a, _ in folds_data])
        pred = np.concatenate([p for _, p in folds_data])
        mask = actual > 0
        mape = float(np.mean(np.abs((actual[mask] - pred[mask]) / actual[mask])) * 100) if mask.any() else float("nan")
        metrics[name] = {
            "mae": round(float(mean_absolute_error(actual, pred)), 2),
            "rmse": round(float(np.sqrt(mean_squared_error(actual, pred))), 2),
            "mape": round(mape, 2) if np.isfinite(mape) else None,
            "folds": usable_folds,
            "test_points": len(actual),
        }
    return metrics


def forecast_revenue(df: pd.DataFrame, horizon: int = 30) -> ForecastResult:
    """Produce a revenue forecast with genuine backtested error metrics."""
    y = daily_series(df)
    notes: list[str] = []
    horizon = max(1, min(int(horizon), 180))

    if y.empty:
        return ForecastResult("none", horizon, [], [], {}, notes=["No data available to forecast."])

    if len(y) < MIN_DAYS_FOR_MODEL:
        mean_val = float(y.mean())
        future_index = pd.date_range(y.index[-1] + pd.Timedelta(days=1), periods=horizon, freq="D")
        spread = float(y.std()) if len(y) > 1 else mean_val * 0.2
        return ForecastResult(
            model="mean_baseline",
            horizon=horizon,
            history=[{"date": d.date().isoformat(), "value": round(float(v), 2)} for d, v in y.items()],
            forecast=[
                {
                    "date": d.date().isoformat(),
                    "value": round(mean_val, 2),
                    "lower": round(max(0.0, mean_val - 1.96 * spread), 2),
                    "upper": round(mean_val + 1.96 * spread, 2),
                }
                for d in future_index
            ],
            metrics={},
            notes=[
                f"Only {len(y)} days of history are available - at least {MIN_DAYS_FOR_MODEL} are "
                "needed to fit a seasonal model. Showing a historical mean baseline."
            ],
            is_baseline=True,
        )

    backtest = _backtest(y, horizon)
    if backtest:
        best = min(backtest, key=lambda k: backtest[k]["rmse"])
    else:
        best = "seasonal_naive_damped"
        notes.append("Not enough history for rolling-origin backtesting.")

    future_index = pd.date_range(y.index[-1] + pd.Timedelta(days=1), periods=horizon, freq="D")
    drivers: list[dict[str, Any]] = []

    # Always fit the calendar model: even when the naive model wins on RMSE, its
    # coefficients give an honest feature-importance view for explainability.
    ridge_model, ridge_origin, _ = _fit_ridge(y)

    if best == "ridge_calendar":
        point = _predict_ridge(ridge_model, ridge_origin, future_index, y.index[-1])
        in_sample = _predict_ridge(ridge_model, ridge_origin, y.index)
    else:
        point = _seasonal_naive(y, future_index)
        in_sample = np.concatenate([y.to_numpy()[:SEASON], y.to_numpy()[:-SEASON]]) if len(y) > SEASON else y.to_numpy()

    if True:
        coefs = np.abs(ridge_model.coef_)
        grouped: dict[str, float] = {}
        for label, c in zip(FEATURE_LABELS, coefs, strict=False):
            grouped[label] = grouped.get(label, 0.0) + float(c)
        total = sum(grouped.values()) or 1.0
        drivers = [
            {"feature": k, "importance_pct": round(v / total * 100, 1)}
            for k, v in sorted(grouped.items(), key=lambda kv: kv[1], reverse=True)
        ]
    # Interval width from backtest residual spread (empirical, not assumed).
    if best in backtest:
        resid_scale = backtest[best]["rmse"]
    else:
        resid_scale = float(np.std(y.to_numpy(dtype=float) - np.asarray(in_sample)[: len(y)]))
    # Uncertainty grows with horizon (random-walk style sqrt widening).
    forecast_rows = []
    for i, (d, v) in enumerate(zip(future_index, point, strict=False), start=1):
        widen = resid_scale * min(2.5, np.sqrt(1 + i / max(14, SEASON * 2)))
        forecast_rows.append(
            {
                "date": d.date().isoformat(),
                "value": round(float(v), 2),
                "lower": round(float(max(0.0, v - 1.96 * widen)), 2),
                "upper": round(float(v + 1.96 * widen), 2),
            }
        )

    metrics = backtest.get(best, {})
    if best == "ridge_calendar":
        notes.append(
            "Ridge regression on calendar features (trend + weekly/yearly Fourier terms). A strong baseline, not a deep time-series model."
        )
    else:
        notes.append(
            "Seasonal naive with damped drift: repeats the last weekly pattern and extrapolates a damped trend."
        )
    notes.append("Model selected automatically by rolling-origin backtest (lowest RMSE).")
    notes.append("Prediction intervals are empirical, derived from backtest residual spread, and widen with horizon.")

    history_tail = y.tail(180)
    return ForecastResult(
        model=best,
        horizon=horizon,
        history=[{"date": d.date().isoformat(), "value": round(float(v), 2)} for d, v in history_tail.items()],
        forecast=forecast_rows,
        metrics=metrics,
        drivers=drivers,
        notes=notes,
        is_baseline=True,
        candidates=[{"model": k, **v} for k, v in backtest.items()],
    )
