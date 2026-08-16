# Machine Learning Methodology

Every metric quoted here is produced by the code in `backend/app/ml/` and can be
reproduced by running the test suite or hitting `/api/v1/model/metrics`.

---

## 1. Forecasting

**Module:** `backend/app/ml/forecasting.py`

### Candidate models

| Model | Method |
|---|---|
| `seasonal_naive_damped` | Repeats the last weekly cycle, adds a geometrically damped drift term estimated from the trailing 8 weeks |
| `ridge_calendar` | Ridge regression on calendar features — linear trend, 3 weekly Fourier harmonics, 2 yearly harmonics, day-of-month — fitted on `log1p(revenue)` |

Fitting in log space keeps predictions non-negative and lets multiplicative
seasonality be captured additively.

### Model selection

Both candidates are evaluated by **rolling-origin backtesting** (3 folds, each
holding out the next `min(horizon, 30)` days). The model with the lowest RMSE
wins for the requested horizon.

Different horizons legitimately select different models:

| Horizon | Winner | Reason |
|---|---|---|
| 7 days | `ridge_calendar` | Trend extrapolation is still accurate over a short window |
| 30 / 90 days | `seasonal_naive_damped` | An extrapolated trend degrades faster than a repeated seasonal pattern |

Candidate metrics for both models are returned by the API and shown in the UI,
so the selection is auditable rather than asserted.

### Trend damping

An unconstrained linear trend in log space compounds exponentially and produces
absurd long-horizon values. Beyond the training window the trend term is damped
geometrically (factor 0.94 per day), so the forecast flattens instead of
exploding. This was added after observing 44% MAPE at 30 days from an
undamped fit.

### Prediction intervals

Intervals come from the **empirical spread of backtest residuals**, not from a
normality assumption the data does not justify. Width grows with horizon
(`sqrt`-style widening, capped at 2.5×) and is clipped at zero.

### Current performance (demo dataset, 74,955 orders)

```
Model:        seasonal_naive_damped (selected at 30d)
MAE:          $37,867
RMSE:         $46,453
MAPE:         25.2%
Backtest:     3 folds, 90 out-of-sample days
```

### Honest limitations

- These are **baseline statistical models**, not ARIMA / Prophet / deep
  learning. The UI labels every forecast as a baseline.
- The model sees only historical revenue and the calendar. It has no knowledge
  of campaigns, pricing changes, launches or one-off deals.
- 25% MAPE on volatile daily revenue means the **direction is more reliable than
  the exact figure** — stated on the Forecast page.

---

## 2. Anomaly Detection

**Module:** `backend/app/ml/anomalies.py`

Two independent methods run over the same series:

| Method | Configuration | Catches |
|---|---|---|
| Rolling z-score | \|z\| ≥ 2.5 vs a trailing mean/std (window ≤ 14, shifted to exclude the current point) | Interpretable level shifts with an explainable severity |
| Isolation Forest | 200 trees, contamination 3%, features: level, day-over-day change, weekday deviation | Multivariate outliers a univariate rule misses |

A point is reported if **either** method flags it, and the response records
which method(s) did. Points confirmed by **both** are surfaced as
higher-confidence in the UI.

### Trailing partial-period handling

Resampling daily data to weekly or monthly buckets creates a final bucket that
may cover only one or two days. Its total is mechanically low, so a naive
detector reports every entity as "dropping ~80%" in the most recent period.

`_drop_partial_tail()` computes the true end of the final bucket and discards it
when it extends beyond the last observed date. Locked in by
`test_no_false_drop_on_partial_trailing_week`.

### Limitations

- Contamination is a fixed prior, not learned. On a dataset with genuinely more
  than 3% outliers, Isolation Forest will under-report.
- The z-score assumes an approximately stable trailing window; during a strong
  trend it flags more points.
- Detection is **statistical, not causal** — it says a value is unusual, not why.

---

## 3. Driver Attribution & Supervised Models

**Module:** `backend/app/ml/models.py`

| Model | Task | Target |
|---|---|---|
| `RandomForestClassifier` | Classification | Is this order in the top revenue quintile? |
| `RandomForestRegressor` | Regression | Predict order revenue |

Random Forests were chosen because the feature set is mixed categorical/numeric,
requires no scaling assumptions, is robust to outliers, and captures
interactions between segment, category and region without manual feature
crosses.

### Feature set

```
Categorical : customer_segment, region, category, channel   (one-hot, min_frequency=5)
Numeric     : quantity, day_of_week, month, is_weekend      (standardised)
```

### Target leakage prevention — important

`unit_price` is **deliberately excluded** from the feature set.

Revenue is derived as `unit_price × quantity`. Including `unit_price` when
predicting a revenue-derived target leaks the answer into the input: the first
version of the classifier scored near-perfectly and meant nothing. Removing it
dropped F1 to a believable 0.70.

This is protected by `test_excludes_leaky_feature`, which asserts `unit_price`
never appears in the trained model's feature list. **Do not remove that test.**

### Evaluation — time-based holdout

Both models train on the **earliest 80%** of orders and are tested on the
**most recent 20%**. A random split would leak future information into training
and inflate every metric. Asserted by `test_uses_time_based_split`.

### Current performance (demo dataset)

```
High-Value Order Classifier
  Accuracy      0.845
  Precision     0.571
  Recall        0.910
  F1            0.702
  Positive rate 0.200   (baseline prevalence)

Order Value Regressor
  MAE           $407.85
  RMSE          $848.55
  R²            0.642
  MAPE          57.1%
  Mean actual   $890.80
```

**Reading these honestly:**

- High recall / modest precision means the classifier catches almost every
  high-value order but raises false alarms. For "which deals deserve attention"
  that trade-off is usually correct; the decision threshold is tunable.
- R² of 0.64 means order attributes explain about two-thirds of revenue
  variance. The remaining third is genuinely outside the available data.

### Explainability

**Permutation importance**, measured on the held-out test set: each feature is
shuffled and the resulting drop in score recorded. Larger drop = more important.

> This is **feature importance, not SHAP.** No SHAP values are computed anywhere
> in this codebase, and none are claimed. The UI states this wherever importance
> is displayed.

Permutation importance is *global* (which features matter across the dataset),
not *local* (why one specific prediction came out as it did). Per-prediction
attribution would require SHAP and is listed under future work.

---

## 4. Reproducing These Numbers

```bash
python scripts/generate_demo_data.py     # deterministic, fixed seed
cd backend && pytest tests/test_ml.py -v

# or via the running API
curl "http://127.0.0.1:8000/api/v1/model/metrics" | python -m json.tool
curl "http://127.0.0.1:8000/api/v1/forecast?horizon=30" | python -m json.tool
```

Models are cached per `(dataset_id, data_version)` where `data_version` is a
content hash, so they retrain automatically when the data changes and never
redundantly when it has not.
