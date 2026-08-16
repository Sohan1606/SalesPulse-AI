"""ML layer: forecasting, anomaly detection and supervised models."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from app.ml import anomalies as A
from app.ml.forecasting import MIN_DAYS_FOR_MODEL, daily_series, forecast_revenue
from app.ml.models import train_high_value_classifier, train_order_value_regressor


class TestForecast:
    @pytest.mark.parametrize("horizon", [7, 30, 90])
    def test_returns_requested_horizon(self, clean_df, horizon):
        result = forecast_revenue(clean_df, horizon)
        assert len(result.forecast) == horizon

    def test_forecast_is_non_negative(self, clean_df):
        result = forecast_revenue(clean_df, 30)
        assert all(p["value"] >= 0 and p["lower"] >= 0 for p in result.forecast)

    def test_interval_brackets_the_point_estimate(self, clean_df):
        result = forecast_revenue(clean_df, 30)
        assert all(p["lower"] <= p["value"] <= p["upper"] for p in result.forecast)

    def test_interval_widens_with_horizon(self, clean_df):
        result = forecast_revenue(clean_df, 60)
        first = result.forecast[0]["upper"] - result.forecast[0]["lower"]
        last = result.forecast[-1]["upper"] - result.forecast[-1]["lower"]
        assert last >= first

    def test_metrics_are_real_and_finite(self, clean_df):
        """The synthetic fixture is perfectly regular, so MAE may legitimately
        be 0. What must always hold is that the metrics are real, finite and
        mathematically consistent (RMSE >= MAE)."""
        result = forecast_revenue(clean_df, 30)
        assert result.metrics["mae"] >= 0
        assert np.isfinite(result.metrics["mae"])
        assert result.metrics["rmse"] >= result.metrics["mae"] - 1e-9
        assert result.metrics["test_points"] > 0

    def test_metrics_are_non_trivial_on_real_data(self, demo_df):
        """Real data has noise, so error must be strictly positive."""
        result = forecast_revenue(demo_df, 30)
        assert result.metrics["mae"] > 0
        assert result.metrics["rmse"] >= result.metrics["mae"]
        assert 0 < result.metrics["mape"] < 100

    def test_forecast_dates_follow_history(self, clean_df):
        result = forecast_revenue(clean_df, 14)
        last_history = pd.Timestamp(result.history[-1]["date"])
        first_forecast = pd.Timestamp(result.forecast[0]["date"])
        assert first_forecast == last_history + pd.Timedelta(days=1)

    def test_declares_itself_a_baseline(self, clean_df):
        result = forecast_revenue(clean_df, 30)
        assert result.is_baseline is True
        assert result.notes

    def test_short_history_falls_back_and_says_so(self):
        df = pd.DataFrame(
            {
                "order_date": pd.date_range("2024-01-01", periods=10, freq="D"),
                "revenue": np.linspace(100, 200, 10),
            }
        )
        result = forecast_revenue(df, 30)
        assert result.model == "mean_baseline"
        assert any(str(MIN_DAYS_FOR_MODEL) in n for n in result.notes)

    def test_empty_input_does_not_crash(self):
        df = pd.DataFrame({"order_date": pd.to_datetime([]), "revenue": []})
        result = forecast_revenue(df, 30)
        assert result.forecast == []

    def test_model_selected_from_backtest_candidates(self, clean_df):
        result = forecast_revenue(clean_df, 30)
        if result.candidates:
            best = min(result.candidates, key=lambda c: c["rmse"])
            assert result.model == best["model"]

    def test_explainability_always_available(self, clean_df):
        """Drivers must be present regardless of which model wins."""
        result = forecast_revenue(clean_df, 30)
        assert result.drivers
        assert sum(d["importance_pct"] for d in result.drivers) == pytest.approx(100, abs=1.5)


class TestAnomalies:
    def test_detects_an_injected_spike(self):
        dates = pd.date_range("2024-01-01", periods=120, freq="D")
        values = np.full(120, 1000.0)
        values[80] = 9000.0  # unmistakable spike
        df = pd.DataFrame({"order_date": dates, "revenue": values})
        result = A.detect(df, freq="D")
        flagged = {a["date"] for a in result["anomalies"]}
        assert dates[80].date().isoformat() in flagged

    def test_stable_series_produces_few_anomalies(self):
        rng = np.random.default_rng(7)
        dates = pd.date_range("2024-01-01", periods=150, freq="D")
        df = pd.DataFrame({"order_date": dates, "revenue": rng.normal(1000, 12, 150)})
        result = A.detect(df, freq="D")
        assert result["summary"]["total"] < 25

    def test_short_series_reports_unavailable(self):
        df = pd.DataFrame(
            {
                "order_date": pd.date_range("2024-01-01", periods=5, freq="D"),
                "revenue": [100] * 5,
            }
        )
        result = A.detect(df)
        assert result["available"] is False

    def test_reports_both_methods(self, demo_df):
        result = A.detect(demo_df, freq="D")
        names = {m["name"] for m in result["methods"]}
        assert names == {"Rolling z-score", "Isolation Forest"}

    def test_no_false_drop_on_partial_trailing_week(self, demo_df):
        """Regression: the final partial bucket looked like a collapse."""
        result = A.entity_anomalies(demo_df, "product_name")
        end = pd.Timestamp(demo_df["order_date"].max())
        for a in result:
            assert pd.Timestamp(a["date"]) <= end

    def test_severity_values_are_valid(self, demo_df):
        result = A.detect(demo_df, freq="W")
        assert all(a["severity"] in {"low", "medium", "high"} for a in result["anomalies"])


class TestSupervisedModels:
    def test_classifier_beats_the_majority_baseline(self, demo_df):
        model = train_high_value_classifier(demo_df, "test")
        assert model is not None
        # A useful model must beat "always predict the majority class" on F1 terms.
        assert model.metrics["f1"] > 0.3
        assert 0.0 <= model.metrics["accuracy"] <= 1.0

    def test_classification_metrics_in_range(self, demo_df):
        model = train_high_value_classifier(demo_df, "test")
        for key in ("accuracy", "precision", "recall", "f1"):
            assert 0.0 <= model.metrics[key] <= 1.0

    def test_regressor_reports_sane_errors(self, demo_df):
        model = train_order_value_regressor(demo_df, "test")
        assert model is not None
        assert model.metrics["mae"] > 0
        assert model.metrics["rmse"] >= model.metrics["mae"]
        assert model.metrics["r2"] <= 1.0

    def test_feature_importance_is_labelled_not_shap(self, demo_df):
        model = train_high_value_classifier(demo_df, "test")
        assert model.feature_importance
        assert any("permutation" in n.lower() for n in model.notes)
        assert not any("shap" in n.lower().replace("not shap", "") for n in model.notes)

    def test_uses_time_based_split(self, demo_df):
        model = train_high_value_classifier(demo_df, "test")
        assert "time" in model.params["split"].lower()
        assert model.train_rows > model.test_rows

    def test_excludes_leaky_feature(self, demo_df):
        """unit_price defines revenue; including it would leak the target."""
        model = train_high_value_classifier(demo_df, "test")
        features = {f["feature"] for f in model.feature_importance}
        assert "unit_price" not in features

    def test_small_dataset_returns_none(self):
        df = pd.DataFrame(
            {
                "order_date": pd.date_range("2024-01-01", periods=10, freq="D"),
                "revenue": range(100, 110),
                "quantity": [1] * 10,
                "unit_price": [10.0] * 10,
            }
        )
        assert train_high_value_classifier(df, "test") is None


def test_daily_series_is_contiguous(clean_df):
    series = daily_series(clean_df)
    assert series.index.freq is not None or len(series) == len(pd.date_range(series.index[0], series.index[-1]))
