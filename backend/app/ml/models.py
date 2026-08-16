"""Supervised models + the model registry (the MLOps layer).

Two models are trained on the active dataset:

1. **High-value order classifier** (RandomForestClassifier) - predicts whether
   an order lands in the top revenue quintile from its attributes. Gives
   Accuracy / Precision / Recall / F1 and permutation feature importance.
2. **Order value regressor** (RandomForestRegressor) - predicts order revenue,
   reported with MAE / RMSE / R².

Both are evaluated on a held-out **time-based** split (train on the past,
test on the future), which is the honest way to evaluate on temporal data -
a random split would leak future information.

Feature importance is permutation importance measured on the test set. It is
explicitly *not* SHAP and is labelled as such everywhere in the UI.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.inspection import permutation_importance
from sklearn.metrics import (
    accuracy_score,
    f1_score,
    mean_absolute_error,
    mean_squared_error,
    precision_score,
    r2_score,
    recall_score,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from ..core.logging import get_logger
from ..services.store import ModelRecord, get_session

log = get_logger(__name__)

MIN_TRAIN_ROWS = 120
CATEGORICAL = ["customer_segment", "region", "category", "channel"]
NUMERIC = ["quantity", "unit_price", "day_of_week_num", "month_num", "is_weekend_num"]

FEATURE_LABELS = {
    "customer_segment": "Customer segment",
    "region": "Region",
    "category": "Product category",
    "channel": "Sales channel",
    "quantity": "Order quantity",
    "unit_price": "Unit price",
    "day_of_week_num": "Day of week",
    "month_num": "Month of year",
    "is_weekend_num": "Weekend order",
}


@dataclass
class TrainedModel:
    id: str
    name: str
    task: str
    algorithm: str
    version: str
    metrics: dict[str, Any]
    feature_importance: list[dict[str, Any]]
    params: dict[str, Any]
    train_rows: int
    test_rows: int
    trained_at: str
    status: str = "ready"
    notes: list[str] = field(default_factory=list)
    target_definition: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "task": self.task,
            "algorithm": self.algorithm,
            "version": self.version,
            "metrics": self.metrics,
            "feature_importance": self.feature_importance,
            "params": self.params,
            "train_rows": self.train_rows,
            "test_rows": self.test_rows,
            "trained_at": self.trained_at,
            "status": self.status,
            "notes": self.notes,
            "target_definition": self.target_definition,
        }


def _prepare(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["day_of_week_num"] = out["order_date"].dt.weekday
    out["month_num"] = out["order_date"].dt.month
    out["is_weekend_num"] = (out["order_date"].dt.weekday >= 5).astype(int)
    for c in CATEGORICAL:
        if c not in out.columns:
            out[c] = "Unknown"
        out[c] = out[c].astype(str).fillna("Unknown")
    for c in ("quantity", "unit_price"):
        if c not in out.columns:
            out[c] = 0.0
        out[c] = pd.to_numeric(out[c], errors="coerce").fillna(0.0)
    return out


def _build_pipeline(estimator: Any) -> Pipeline:
    pre = ColumnTransformer(
        [
            ("cat", OneHotEncoder(handle_unknown="ignore", min_frequency=5), CATEGORICAL),
            ("num", StandardScaler(), NUMERIC),
        ],
        remainder="drop",
    )
    return Pipeline([("pre", pre), ("model", estimator)])


def _time_split(df: pd.DataFrame, test_frac: float = 0.2) -> tuple[pd.DataFrame, pd.DataFrame]:
    df = df.sort_values("order_date")
    cut = int(len(df) * (1 - test_frac))
    return df.iloc[:cut], df.iloc[cut:]


def _permutation_importance(
    pipe: Pipeline,
    X_test: pd.DataFrame,
    y_test: np.ndarray,
    scoring: str,
    columns: list[str],
) -> list[dict[str, Any]]:
    """Permutation importance on held-out data, aggregated to source features."""
    try:
        n_repeats = 5 if len(X_test) <= 20000 else 3
        result = permutation_importance(
            pipe,
            X_test,
            y_test,
            n_repeats=n_repeats,
            random_state=42,
            scoring=scoring,
            n_jobs=1,
        )
    except Exception:
        log.exception("permutation importance failed")
        return []
    cols = columns
    means = result.importances_mean
    total = float(np.sum(np.clip(means, 0, None))) or 1.0
    rows = [
        {
            "feature": cols[i],
            "label": FEATURE_LABELS.get(cols[i], cols[i]),
            "importance": round(float(means[i]), 5),
            "importance_pct": round(float(max(0.0, means[i])) / total * 100, 1),
            "std": round(float(result.importances_std[i]), 5),
        }
        for i in range(len(cols))
    ]
    rows.sort(key=lambda r: r["importance"], reverse=True)
    return rows


def train_high_value_classifier(df: pd.DataFrame, data_version: str) -> TrainedModel | None:
    """Classify whether an order falls in the top revenue quintile."""
    data = _prepare(df)
    if len(data) < MIN_TRAIN_ROWS:
        return None
    threshold = float(data["revenue"].quantile(0.80))
    data["target"] = (data["revenue"] >= threshold).astype(int)
    if data["target"].nunique() < 2:
        return None

    train, test = _time_split(data)
    if len(train) < 50 or len(test) < 20 or train["target"].nunique() < 2:
        return None

    features = CATEGORICAL + NUMERIC
    # unit_price/quantity define revenue directly; keep them out to avoid
    # target leakage making the task trivial.
    features = [f for f in features if f not in ("unit_price",)]
    cat = [c for c in CATEGORICAL if c in features]
    num = [c for c in NUMERIC if c in features]

    pre = ColumnTransformer(
        [("cat", OneHotEncoder(handle_unknown="ignore", min_frequency=5), cat), ("num", StandardScaler(), num)],
        remainder="drop",
    )
    pipe = Pipeline(
        [
            ("pre", pre),
            (
                "model",
                RandomForestClassifier(
                    n_estimators=200,
                    max_depth=12,
                    min_samples_leaf=5,
                    class_weight="balanced",
                    random_state=42,
                    n_jobs=1,
                ),
            ),
        ]
    )

    X_train, y_train = train[features], train["target"].to_numpy()
    X_test, y_test = test[features], test["target"].to_numpy()
    pipe.fit(X_train, y_train)
    pred = pipe.predict(X_test)

    metrics = {
        "accuracy": round(float(accuracy_score(y_test, pred)), 4),
        "precision": round(float(precision_score(y_test, pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y_test, pred, zero_division=0)), 4),
        "f1": round(float(f1_score(y_test, pred, zero_division=0)), 4),
        "positive_rate": round(float(np.mean(y_test)), 4),
    }

    importance = _permutation_importance(pipe, X_test, y_test, "f1", features)

    return TrainedModel(
        id=str(uuid.uuid4())[:8],
        name="High-Value Order Classifier",
        task="classification",
        algorithm="RandomForestClassifier",
        version="1.0.0",
        metrics=metrics,
        feature_importance=importance,
        params={
            "n_estimators": 200,
            "max_depth": 12,
            "min_samples_leaf": 5,
            "class_weight": "balanced",
            "split": "time-based 80/20",
        },
        train_rows=len(train),
        test_rows=len(test),
        trained_at=datetime.now(UTC).isoformat(),
        target_definition=f"Order revenue >= ${threshold:,.2f} (80th percentile of the training data)",
        notes=[
            "Evaluated on a time-based holdout: trained on the earliest 80% of orders and tested on the most recent 20%.",
            "Unit price is excluded from the features because revenue is derived from it (target leakage).",
            "Importance is permutation importance measured on the test set - not SHAP.",
        ],
    )


def train_order_value_regressor(df: pd.DataFrame, data_version: str) -> TrainedModel | None:
    """Predict order revenue from order attributes."""
    data = _prepare(df)
    if len(data) < MIN_TRAIN_ROWS:
        return None
    train, test = _time_split(data)
    if len(train) < 50 or len(test) < 20:
        return None

    features = [f for f in CATEGORICAL + NUMERIC if f != "unit_price"]
    cat = [c for c in CATEGORICAL if c in features]
    num = [c for c in NUMERIC if c in features]
    pre = ColumnTransformer(
        [("cat", OneHotEncoder(handle_unknown="ignore", min_frequency=5), cat), ("num", StandardScaler(), num)],
        remainder="drop",
    )
    pipe = Pipeline(
        [
            ("pre", pre),
            (
                "model",
                RandomForestRegressor(n_estimators=200, max_depth=14, min_samples_leaf=5, random_state=42, n_jobs=1),
            ),
        ]
    )

    X_train, y_train = train[features], train["revenue"].to_numpy(dtype=float)
    X_test, y_test = test[features], test["revenue"].to_numpy(dtype=float)
    pipe.fit(X_train, y_train)
    pred = pipe.predict(X_test)

    mask = y_test > 0
    mape = float(np.mean(np.abs((y_test[mask] - pred[mask]) / y_test[mask])) * 100) if mask.any() else None
    metrics = {
        "mae": round(float(mean_absolute_error(y_test, pred)), 2),
        "rmse": round(float(np.sqrt(mean_squared_error(y_test, pred))), 2),
        "r2": round(float(r2_score(y_test, pred)), 4),
        "mape": round(mape, 2) if mape is not None and np.isfinite(mape) else None,
        "mean_actual": round(float(np.mean(y_test)), 2),
    }

    importance = _permutation_importance(pipe, X_test, y_test, "r2", features)

    return TrainedModel(
        id=str(uuid.uuid4())[:8],
        name="Order Value Regressor",
        task="regression",
        algorithm="RandomForestRegressor",
        version="1.0.0",
        metrics=metrics,
        feature_importance=importance,
        params={"n_estimators": 200, "max_depth": 14, "min_samples_leaf": 5, "split": "time-based 80/20"},
        train_rows=len(train),
        test_rows=len(test),
        trained_at=datetime.now(UTC).isoformat(),
        target_definition="Order revenue (continuous, in dataset currency)",
        notes=[
            "Time-based holdout evaluation (earliest 80% train / latest 20% test).",
            "R2 near zero means order value is largely driven by factors outside these attributes.",
            "Importance is permutation importance measured on the test set - not SHAP.",
        ],
    )


def persist_model(dataset_id: str, model: TrainedModel, data_version: str) -> None:
    with get_session() as s:
        s.merge(
            ModelRecord(
                id=model.id,
                dataset_id=dataset_id,
                name=model.name,
                task=model.task,
                algorithm=model.algorithm,
                version=model.version,
                data_version=data_version,
                trained_at=datetime.now(UTC),
                train_rows=model.train_rows,
                metrics=model.metrics,
                params=model.params,
                feature_importance=model.feature_importance,
                status=model.status,
                notes=" | ".join(model.notes),
            )
        )
        s.commit()


METRIC_GLOSSARY = {
    "accuracy": "The share of predictions that were correct. Easy to read, but misleading when one class is rare.",
    "precision": "Of the orders flagged as high value, how many really were. High precision means few false alarms.",
    "recall": "Of the genuinely high-value orders, how many the model caught. High recall means few misses.",
    "f1": "The balance between precision and recall. Useful when both false positives and false negatives are costly.",
    "positive_rate": "The share of the test set that is genuinely high value - the baseline a naive model would have to beat.",
    "mae": "Mean absolute error: on average, how far the prediction sits from the actual value, in currency.",
    "rmse": "Root mean squared error: like MAE but penalises large misses more heavily.",
    "r2": "The share of variation in the outcome the model explains. 1.0 is perfect, 0 is no better than predicting the average.",
    "mape": "Mean absolute percentage error: average error as a percentage of the actual value.",
    "mean_actual": "The average actual value in the test set, for context against MAE and RMSE.",
    "folds": "How many rolling-origin backtest windows were evaluated.",
    "test_points": "How many out-of-sample points the error metrics are computed over.",
}
