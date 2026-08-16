# SalesPulse AI

**A cloud-ready sales intelligence platform that turns raw CSV sales data into ranked, evidence-backed decisions.**

Upload a sales export and SalesPulse validates it, cleans it, analyses it, forecasts it, detects anomalies, explains what changed and why — then tells you what to do about it, with the numbers behind every claim.

<p align="center">
  <img src="docs/screenshots/overview.png" alt="SalesPulse AI overview dashboard" width="100%">
</p>

---

## Problem

Sales teams already have dashboards. What they don't have is answers.

A typical BI tool shows that revenue moved 12%. It doesn't say **which region drove it**, whether the change is **statistically unusual or ordinary noise**, what it implies for **next month**, or **what to do on Monday morning**. The analyst fills that gap manually — pulling pivot tables, eyeballing trends, and writing the narrative by hand, every reporting cycle.

That work is repetitive, slow, and inconsistent between analysts.

## Solution

SalesPulse automates the analyst's reasoning chain, not just the charting:

```
DATA → INSIGHTS → PREDICTIONS → RECOMMENDATIONS → DECISIONS
```

Every screen answers three questions: **What happened? Why did it happen? What should I do?**

Concretely, the platform:

- ingests arbitrary sales CSVs, auto-mapping ~15 common column-naming conventions
- cleans and profiles the data, reporting a transparent quality score and every transformation applied
- computes period-over-period analytics across region, product, category, segment, channel and country
- attributes revenue change to specific drivers (*"North America contributed 49.9% of the increase"*)
- detects anomalies with two independent statistical methods
- forecasts revenue with backtested error bounds
- generates ranked insights, each with observation → interpretation → recommended action
- answers free-text questions grounded strictly in the computed analytics

---

## Screenshots

| Decision Center | AI Insights |
|---|---|
| ![Decision Center](docs/screenshots/decisions.png) | ![AI Insights](docs/screenshots/insights.png) |

| Forecast | Model / MLOps |
|---|---|
| ![Forecast](docs/screenshots/forecast.png) | ![MLOps](docs/screenshots/model.png) |

---

## Architecture

### Processing pipeline

```
Data Sources  (CSV upload · bundled demo dataset)
     |
     v
Ingestion & Validation      schema mapping · alias detection · type coercion
     |
     v
Preprocessing               imputation · deduplication · feature engineering
     |
     v
Data Quality Scoring        weighted composite + full transformation log
     |
     v
Analytics Engine            KPIs · breakdowns · driver attribution · funnel
     |
     v
ML Layer
     |-- Forecasting          backtest-selected baseline models
     |-- Anomaly Detection    rolling z-score + Isolation Forest
     +-- Driver Attribution   RandomForest + permutation importance
     |
     v
AnalyticsContext            single structured object of everything computed
     |
     v
Reasoning Engine            deterministic; LLM-ready provider interface
     |
     v
FastAPI                     21 REST endpoints · OpenAPI · structured errors
     |
     v
Frontend Dashboard          10 pages · SVG + Canvas · zero runtime deps
     |
     v
Decision Center / Falcon Analyst
```

### System components

```mermaid
flowchart TB
    subgraph client["Browser"]
        UI["SPA — ES modules<br/>hand-built SVG + Canvas charts"]
    end

    subgraph api["FastAPI application"]
        R["REST API /api/v1<br/>validation · error handling · metrics"]
        SVC["Ingestion service<br/>schema mapping · cleaning · quality scoring"]
        AN["Analytics engine<br/>KPIs · breakdowns · attribution · funnel"]
        ML["ML services<br/>forecasting · anomalies · supervised models"]
        AI["Reasoning layer<br/>context builder · insights · decisions · assistant"]
    end

    subgraph data["Data layer"]
        DB[("SQLAlchemy<br/>SQLite → PostgreSQL")]
        FS[("Processed datasets<br/>Parquet → object storage")]
    end

    UI -->|"fetch, relative URLs"| R
    R --> SVC & AN & ML & AI
    SVC --> DB & FS
    AN --> FS
    ML --> FS
    AI --> AN & ML
    AI -.->|"pluggable, not enabled"| LLM["External LLM"]

    style UI fill:#FFDFCA,stroke:#FF6900
    style AI fill:#FFDFCA,stroke:#FF6900
    style LLM fill:#f0f0f0,stroke:#999,stroke-dasharray: 4 4
```

**Layering rule:** no business logic lives in UI components. The browser renders; the API computes. Every number on screen traces to a single computation in `analytics/` or `ml/`.

---

## Features

| Area | What it does |
|---|---|
| **Analytics** | Period-over-period KPIs, revenue attribution, regional/product/segment/channel breakdowns, behavioural funnel |
| **Machine learning** | Random Forest classifier + regressor, evaluated on a time-based holdout |
| **Forecasting** | Two baseline models auto-selected by rolling-origin backtest, with empirical prediction intervals |
| **Anomaly detection** | Rolling z-score + Isolation Forest; points flagged by both are marked higher-confidence |
| **AI insights** | 9 analytical generators producing ranked, evidence-backed insights |
| **Decision support** | Insights converted to decisions with itemised confidence and stated impact assumptions |
| **Assistant** | "Falcon Analyst" — intent detection → analytics query → grounded answer + evidence + action |
| **Data pipeline** | Adaptive schema mapping, cleaning, validation, quality scoring, documented transformations |
| **API** | 21 documented REST endpoints, OpenAPI schema, structured errors |
| **MLOps** | Model registry, data versioning, cached retraining, evaluation metrics with plain-English glossary |
| **Monitoring** | Health checks, rolling latency/error metrics, component status |
| **DevOps** | Multi-stage Docker build, docker-compose (SQLite/Postgres/nginx profiles), 4-stage CI |
| **Security** | Filename sanitisation, streamed upload caps, parameterised SQL, no stack traces to users, startup misconfiguration warnings |

---

## Tech Stack

**Backend** — Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, pandas, NumPy, scikit-learn
**Frontend** — Vanilla ES modules, hand-built SVG charts, Canvas 2D, CSS custom properties
**Data** — SQLite (dev) → PostgreSQL (prod), Parquet for processed datasets
**Testing** — pytest (146 tests), Playwright (UI, interaction and accessibility audits)
**Tooling** — Ruff, Docker, GitHub Actions

### Why no frontend framework or chart library?

A deliberate call, not laziness. The app needs ~7 chart types with a specific visual language and a handful of pages. React + a charting library would add several hundred KB and still require heavy theme overrides to look like this. Hand-built SVG gives full control over the visual language, renders responsively via `viewBox`, ships an accessible `<table>` fallback per chart, and keeps the payload tiny — **zero runtime dependencies in the browser.**

The tradeoff is real: no virtual DOM diffing, so pages re-render wholesale. At this scale (a few hundred DOM nodes per page) that is imperceptible, and the code stays direct. At 10× the surface area I would reach for a framework — see *What I would improve at scale*.

---

## Data Pipeline

```
Raw CSV
  → parse (encoding + delimiter fallbacks)
  → map columns (canonical schema, ~15 alias families)
  → coerce types (currency strings, accounting negatives, mixed date formats)
  → validate (required fields, positive revenue)
  → clean (impute, deduplicate on business keys, drop invalid rows)
  → derive (revenue / profit / unit_price where inferable)
  → feature engineering (calendar features, margin)
  → profile (quality score + full transformation log)
  → Analytics · ML · Insights · Dashboard
```

The **Data** page shows every stage applied to your file, with row counts. Nothing is silently modified.

**Quality score** is a weighted composite of four measured penalties: missing values (35%), duplicates (25%), invalid dates (25%), invalid numerics (15%).

**Canonical schema:** `order_id`, `order_date`, `customer_id`, `customer_segment`, `product_id`, `product_name`, `category`, `region`, `country`, `channel`, `quantity`, `unit_price`, `revenue`, `cost`, `profit`.

Only a **date column** and a **revenue signal** (revenue, or unit price × quantity) are strictly required. Columns named `Invoice Date`, `Sales Amount`, `Qty`, `CustomerID`, `Ship Country` and similar are detected automatically.

---

## ML Approach

Models are chosen to fit the data, not to pad a résumé.

### Forecasting — two baselines, selected by backtest

| Model | Approach |
|---|---|
| `seasonal_naive_damped` | Repeats the last weekly pattern, extrapolates a damped drift |
| `ridge_calendar` | Ridge regression on trend + weekly/yearly Fourier terms, fitted in log space |

Both are evaluated by **rolling-origin backtesting** (3 folds), and the lowest-RMSE model wins for the requested horizon. Different horizons legitimately select different models — the ridge model wins at 7 days, the seasonal naive at 30+, because an extrapolated trend degrades faster than a repeated seasonal pattern.

**Prediction intervals** come from the empirical spread of backtest residuals, widening with horizon (capped) — not from a distributional assumption the data doesn't justify.

> These are **baseline statistical models**, and the UI says so on every forecast. No ARIMA/Prophet/LSTM claims.

### Anomaly detection — two independent signals

- **Rolling z-score** (|z| ≥ 2.5 against a trailing window) — interpretable, gives explainable severity
- **Isolation Forest** (200 trees) over level, day-over-day change and weekday deviation — catches multivariate outliers a univariate rule misses

Each anomaly reports which method(s) flagged it. Agreement between both is surfaced as higher confidence.

### Supervised models

| Model | Task | Why |
|---|---|---|
| `RandomForestClassifier` | Is this order in the top revenue quintile? | Handles mixed categorical/numeric features without heavy preprocessing; robust to outliers |
| `RandomForestRegressor` | Predict order revenue | Same, plus captures non-linear interactions between segment/category/region |

Both use a **time-based 80/20 split** — trained on the earliest 80% of orders, tested on the most recent 20%. A random split would leak future information into training and inflate the metrics.

`unit_price` is **excluded** from features because revenue is derived from it — including it would leak the target and make the task trivially easy.

---

## Evaluation

Live metrics from the bundled demo dataset (74,955 orders, 24 months):

| Model | Metrics |
|---|---|
| High-Value Order Classifier | Accuracy **0.845** · Precision **0.571** · Recall **0.910** · F1 **0.702** (positive rate 0.200) |
| Order Value Regressor | MAE **$407.85** · RMSE **$848.55** · R² **0.642** · MAPE 57.1% |
| Revenue Forecaster (30d) | MAE **$37,867** · RMSE **$46,453** · MAPE **25.2%** over 90 out-of-sample days |

**Reading these honestly:**

- The classifier has high recall (0.91) but modest precision (0.57) — it catches almost every high-value order but raises false alarms. For a "which deals deserve attention" use case that trade-off is usually right; the threshold is tunable.
- The regressor's R² of 0.64 means order attributes explain about two-thirds of revenue variance. The rest is genuinely outside the data.
- 25% forecast MAPE on daily revenue is reasonable for a baseline on volatile data. **Treat the direction as more reliable than the exact figure** — which is exactly what the UI says.

The **Model / MLOps** page explains every metric in plain language ("F1 balances precision and recall and is useful when both false positives and false negatives matter").

### Explainability

**Permutation importance** measured on the held-out test set: each feature is shuffled and the resulting score drop recorded.

> This is **feature importance, not SHAP.** No SHAP values are computed, so none are claimed — the UI labels this explicitly wherever importance is shown.

---

## The AI layer — and what "AI" means here

This is the part most portfolio projects fake, so it's worth being precise.

**The assistant is not a keyword-to-canned-string lookup.** The pipeline is:

```
question → intent detection → entity resolution → analytics query
        → evidence assembly → reasoning → answer + evidence + action
```

Intent classification selects a **query plan**. The plan executes against a structured `AnalyticsContext` — a single object holding the computed totals, deltas, dimensional breakdowns, drivers, anomalies, customer/product analytics, funnel and forecast. The response text is generated from **whatever the numbers turn out to be**, including branching on them: a revenue answer states whether the move was volume-led or price/mix-led by comparing the order-count delta against the AOV delta.

If the data can't support an answer, it says so ("This dataset has no cost column, so margin cannot be calculated").

**Insights work the same way.** Nine analytical generators inspect the context, apply explicit materiality thresholds (e.g. only report a decline beyond −5% on a dimension holding ≥4% of revenue), and emit an insight *only if the evidence clears the bar* — carrying the figures that triggered it. They're then scored and ranked so the most material item surfaces first.

**No external LLM is called in this deployment**, and the UI labels the engine `deterministic-analytics` everywhere. The `LLMProvider` protocol in `ai/reasoner.py` allows one to be plugged in: it receives the *same* grounded context, so an LLM would rephrase the answer without inventing facts. Set `LLM_PROVIDER=openai` and supply a key to enable that path.

**Decision confidence is a heuristic and is labelled as one.** It's a bounded score from five named components (evidence count, statistical strength, effect size, data volume, period coverage), and the Decision Center shows the full breakdown so you can see exactly how each score was reached. It is **not** a model probability. Likewise, "expected impact" is an arithmetic scenario with its assumption printed on the card — not a prediction.

---

## Local Setup

**Requirements:** Python 3.12+

```bash
git clone <repository-url>
cd salespulse-ai

python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r backend/requirements-dev.txt

# Generate the demo dataset (~75k orders, deterministic seed)
python scripts/generate_demo_data.py

# Start the API — it also serves the frontend
cd backend
uvicorn app.main:app --reload --port 8000
```

Open **http://localhost:8000** — the demo dataset loads automatically on first boot, so the app is never empty.

API documentation: **http://localhost:8000/api/docs**

### Tests

```bash
cd backend && pytest                       # 146 tests
pytest --cov=app --cov-report=term-missing

# Browser audits (requires a running server)
python -m playwright install chromium
python scripts/audit_ui.py                 # console errors, overflow, responsive, a11y
python scripts/audit_interactions.py       # filters, assistant, upload, export, retrain
```

### Lint

```bash
ruff check backend scripts
ruff format --check backend scripts
```

---

## Docker Setup

```bash
# API + frontend, SQLite-backed  →  http://localhost:8000
docker compose up --build

# With PostgreSQL instead of SQLite
DATABASE_URL="postgresql+psycopg://salespulse:yourpassword@postgres:5432/salespulse" \
  docker compose --profile postgres up --build

# With an nginx edge tier in front  →  http://localhost:8080
docker compose --profile edge up --build
```

The image is a **multi-stage build** (deps compiled in a builder stage, discarded from the runtime layer), runs as a **non-root user** (`uid 10001`), and declares a `HEALTHCHECK` against `/api/v1/health`.

> **Honest note:** Docker was not available in the environment where this was developed, so the Dockerfiles and compose file are **statically validated** (all `COPY` paths verified to exist, YAML parsed, no secrets) and built + smoke-tested by the `docker` job in CI — but I have not personally run `docker compose up` on this machine. The CI job builds the image, boots the container, and fails the pipeline if `/api/v1/health` or the analytics endpoint doesn't respond.

---

## Environment Variables

Copy `.env.example` to `.env`. **No secrets are committed, and none are ever sent to the browser.**

| Variable | Default | Purpose |
|---|---|---|
| `ENVIRONMENT` | `development` | Deployment environment label |
| `LOG_LEVEL` | `INFO` | Log verbosity |
| `DATABASE_URL` | `sqlite:///./data/salespulse.db` | SQLAlchemy DSN — swap for a Postgres URL in production |
| `MAX_UPLOAD_MB` | `25` | Upload size cap, enforced while streaming |
| `MAX_ROWS` | `500000` | Row-count cap per dataset |
| `CORS_ORIGINS` | `*` | Comma-separated allowed origins |
| `LLM_PROVIDER` | `deterministic` | `deterministic` or `openai` |
| `LLM_API_KEY` | *(unset)* | Only required when `LLM_PROVIDER=openai` |
| `LLM_MODEL` | `gpt-4o-mini` | Model name for the LLM path |

---

## API

Base path `/api/v1`. Full interactive documentation at `/api/docs`.

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/health` | Component health + rolling metrics |
| `GET` | `/monitoring` | API latency, error rate, pipeline status |
| `POST` | `/data/upload` | Upload and process a CSV |
| `POST` | `/data/demo` | Activate the bundled demo dataset |
| `GET` | `/data/datasets` | List registered datasets |
| `POST` | `/data/activate/{id}` | Switch the active dataset |
| `DELETE` | `/data/datasets/{id}` | Delete a dataset |
| `GET` | `/data/quality` | Quality score, schema, transformation log |
| `GET` | `/data/preview` | Preview processed rows |
| `GET` | `/data/export` | Export `summary` / `orders` / `insights` as CSV |
| `GET` | `/analytics/overview` | KPIs, revenue performance, drivers, funnel |
| `GET` | `/analytics/sales` | Trend + breakdowns across every dimension |
| `GET` | `/analytics/customers` | Segments, retention, opportunity map |
| `GET` | `/analytics/products` | Performance + opportunity matrix |
| `GET` | `/analytics/filters` | Available filter values and date bounds |
| `GET` | `/forecast` | Forecast with intervals, backtest metrics, drivers |
| `GET` | `/anomalies` | Detected anomalies with method attribution |
| `GET` | `/insights` | Ranked insights with evidence |
| `GET` | `/decisions` | Decision cards with confidence breakdown |
| `POST` | `/assistant/ask` | Grounded question answering |
| `GET` | `/model/metrics` | Train/return models with real evaluation metrics |
| `POST` | `/model/retrain` | Force retraining |
| `GET` | `/model/registry` | Training run history |

All analytics endpoints accept `window`, `start`, `end`, `dataset_id` and dimension filters (`region`, `category`, `segment`, `channel`, `product`, `country`).

Errors return a consistent shape and **never leak stack traces**:

```json
{ "error": "Could not process this dataset",
  "detail": "Missing required column: a date column is needed to build a time series.",
  "code": "http_422" }
```

---

## Cloud Architecture

The project is **cloud-ready**, not cloud-deployed. Nothing here runs on AWS/Azure/GCP today; this is the target topology the code is structured for.

```mermaid
flowchart LR
    U["Users"] --> CDN["CDN<br/>CloudFront / Front Door / Cloud CDN"]
    CDN --> S["Static frontend<br/>S3 / Blob / GCS"]
    CDN --> LB["Load balancer"]
    LB --> APP["FastAPI containers<br/>ECS Fargate / Container Apps / Cloud Run"]
    APP --> PG[("PostgreSQL<br/>RDS / Flexible Server / Cloud SQL")]
    APP --> OBJ[("Object storage<br/>processed datasets + model artifacts")]
    APP --> MON["Monitoring<br/>CloudWatch / Monitor / Cloud Logging"]

    style APP fill:#FFDFCA,stroke:#FF6900
```

**What makes it portable today:**

- Configuration is entirely environment-driven — no hardcoded hosts, paths or credentials
- `DATABASE_URL` swaps SQLite for PostgreSQL with no code change
- Processed datasets are written through a storage abstraction (local volume → object storage)
- The app is stateless apart from the dataset cache, so it scales horizontally
- `/api/v1/health` is a container-orchestrator-ready health probe
- Structured JSON logs are ready for any log aggregator

**Three clearly distinct modes:**

| Mode | Status | Command |
|---|---|---|
| Local development | ✅ Verified working | `uvicorn app.main:app --reload` |
| Docker deployment | ✅ Configured, CI-built | `docker compose up --build` |
| Cloud deployment | 📋 Architecture documented, not deployed | — |

---

## Monitoring & MLOps

**Monitoring** — the app tracks API request count, average/p95 latency and error rate over a bounded rolling window (last 500 requests), plus database, analytics-engine and model status. Surfaced on the Model/MLOps page and at `/api/v1/monitoring`. In cloud deployment these would be exported to Prometheus or CloudWatch rather than held in-process.

**MLOps loop:**

```
data version (content hash) → training → time-based evaluation
    → model registry (SQL) → in-process serving → monitoring → retraining
```

Every dataset gets a **content-hash data version**. Models are cached per `(dataset, data_version)` pair, so they retrain automatically when the data changes and never redundantly when it hasn't. Every training run is recorded in a `model_runs` registry table with its metrics, parameters and data version. Retraining can be triggered manually from the UI or via `POST /model/retrain`.

---

## CI/CD

Four stages in `.github/workflows/ci.yml`, each of which genuinely fails the build:

1. **Lint** — `ruff check` + `ruff format --check`
2. **Test** — 146 pytest tests with coverage reporting
3. **E2E** — boots the server and runs three Playwright audits: UI (console errors, layout overflow across eight viewports, touch targets), interactions (30 functional checks), and accessibility (landmarks, labels, keyboard, contrast, reduced motion)
4. **Docker** — multi-stage build, boots the container, smoke-tests `/health` and an analytics endpoint, exports a deployment artifact

---

## Testing

**146 backend tests** covering behaviour, not line count:

- **Ingestion** — alias mapping, currency/accounting-negative parsing, date fallbacks, deduplication, derived fields, quality scoring
- **Analytics** — verified against a synthetic dataset with a *known* 100% growth pattern, so assertions check the arithmetic rather than just "it ran"
- **ML** — an injected spike must be detected; intervals must bracket the point estimate and widen with horizon; classifier must beat baseline; leaky features must be excluded
- **API** — every endpoint, all 6 assistant intents, validation failures, and confirmation that errors never leak tracebacks

Plus three **Playwright audit scripts**, all run in CI:

| Script | Checks |
|---|---|
| `audit_ui.py` | Console errors, horizontal overflow, stuck skeletons, dead buttons, unnamed buttons, touch-target size — across **8 viewports** (1920/1440/1280/1024/768/430/390/375) |
| `audit_interactions.py` | 30 end-to-end functional checks: filters, assistant, upload, export, retrain, decision approval |
| `audit_a11y.py` | Landmarks, accessible names, chart text alternatives, keyboard reachability, visible focus, contrast ratio, reduced-motion |

Several tests exist specifically because they caught real bugs during development — for example `test_synthetic_order_id_does_not_mask_duplicates` and `test_no_false_drop_on_partial_trailing_week`.

---

## Project Structure

```
backend/
  app/
    api/routes/      health · data · analytics · intelligence · mlops
    analytics/       engine.py — all KPI/breakdown/attribution maths
    ml/              forecasting.py · anomalies.py · models.py
    ai/              context.py · insights.py · decisions.py · reasoner.py
    services/        ingestion.py · datasets.py · store.py
    core/            config · logging · serialization
    schemas/         Pydantic request/response models
  tests/             146 tests
frontend/
  js/
    pages/           one module per route
    components/      ui.js · assistant.js
    charts/          primitives.js · charts.js · canvas.js
    services/        api.js · store.js
    utils/           format.js
  css/               tokens · base · components · layout · charts
scripts/             generate_demo_data.py · audit_ui.py · audit_interactions.py
docker/              Dockerfile.backend · Dockerfile.frontend · nginx.conf
.github/workflows/   ci.yml
```

---

## Demo Data

`scripts/generate_demo_data.py` produces ~75,000 orders across 24 months from a fixed seed, engineered to tell a coherent business story rather than look like noise:

- compounding growth with a deliberate mid-2025 plateau
- weekly seasonality (B2B weekday-heavy) and yearly seasonality (Q4 peak, February trough, Black Friday spike)
- segment behaviour: Enterprise averages ~3× Consumer order value
- regional narratives: North America compounding (+57%), West declining
- product lifecycles: rising stars, steady cash cows, declining hardware lines
- four labelled anomalies with plausible causes (viral launch, regional campaign, channel outage, Black Friday)

This matters: the analytics, insights and models are only convincing if the underlying data behaves like a real business. Purely random data produces meaningless insights.

---

## Accessibility & Performance

- Semantic HTML, ARIA labels, skip link, visible focus states, full keyboard navigation
- **Every chart ships a screen-reader `<table>` fallback** with the same data
- `prefers-reduced-motion` respected throughout; Canvas animations pause off-screen via `IntersectionObserver`
- Zero browser runtime dependencies; no external fonts or image assets
- Canvas rendering is DPR-aware and redraws via `ResizeObserver`
- Verified free of horizontal overflow and console errors at 1600px, 1280px, 834px and 390px

---

## Portfolio Story

### Why I built it

I wanted to build the thing that sits *between* a BI dashboard and a data analyst — something that doesn't just visualise numbers but reasons about them. The interesting problem isn't drawing a line chart; it's deciding **which of a hundred true statements about the data is the one worth showing first.**

### Engineering challenge

The hardest part was **making the AI layer genuinely non-fake.** The easy version is `if "revenue" in question: return "Revenue increased..."`. I wanted answers that would still be correct if the data changed completely.

The solution was to separate the **context builder** from the **reasoner**. `build_context()` computes one structured object holding every statistic the system knows. The reasoning layer may only reference values in that object, and picks a query plan from detected intent rather than pattern-matching to a response string. The result branches on the actual numbers — it tells you whether growth was volume-led or price-led by comparing deltas, and admits when the data can't answer.

That design also made the LLM question easy: since the context is already a serialisable object, plugging in an LLM means passing the same grounded evidence into a prompt. The architecture doesn't change.

### Architecture decision

**No frontend framework.** With ~7 bespoke chart types and a strong visual identity, React plus a charting library would have meant hundreds of KB and constant fighting with library theming. Hand-built SVG gave full control, responsive rendering, accessible fallbacks, and a zero-dependency browser payload. I documented the tradeoff rather than pretending it's free — page-level re-rendering is the cost, and it's invisible at this scale.

### ML decision

**Choosing a boring model on purpose.** I could have reached for Prophet or an LSTM and claimed "deep learning forecasting". Instead I implemented two baselines and let a **rolling-origin backtest** pick the winner per horizon. The outcome was more interesting than a fancy model would have been: ridge regression wins at 7 days, seasonal naive wins at 30+, because extrapolated trends degrade faster than repeated seasonal patterns. That's a real finding, produced by honest evaluation.

I also caught myself building a leak — the first version of the classifier included `unit_price`, which revenue is derived from. Metrics looked excellent and meant nothing. Removing it dropped F1 to a believable 0.70. There's now a test asserting the feature stays excluded.

### Cloud decision

I deliberately **didn't claim a cloud deployment.** Docker, compose and CI are real and working; the AWS/Azure/GCP topology is documented as a target, and the README states plainly which of the three modes are verified. A recruiter can tell the difference between "cloud-ready with working containerisation" and "Powered by AWS ✨" on a project that only ever ran on localhost — and the first one is more credible.

### What I learned

- **Honest evaluation changes designs.** Time-based splits and backtesting produced worse-looking but trustworthy numbers, and revealed which model actually generalises.
- **Automated auditing finds what manual review misses.** The Playwright audit caught 38 issues across viewports in one run — including an `.sr-only` accessibility helper that was itself causing horizontal overflow, and a `[hidden]` attribute silently overridden by `display: flex`.
- **The demo data is part of the product.** My first generated dataset had a 99.4% repeat-purchase rate — a mathematical artifact of too few customers. Insights derived from implausible data are worthless regardless of how good the code is.
- **Labelling limitations builds more trust than hiding them.** The Settings page has a "what this build actually does" section that states plainly where a heuristic is used. That's more convincing than a confidence number with no explanation.

### What I would improve at scale

- **Move analytics out of pandas.** In-process DataFrames cap the dataset at what fits in memory. Beyond a few million rows I'd push aggregation into DuckDB or a warehouse and stream results.
- **Adopt a framework for the frontend** once the surface area grows — the current page-level re-render is fine now, but wouldn't survive real-time collaborative features.
- **Async training with a job queue.** Model training currently blocks a request (cached, but still). Celery or ARQ with a progress channel would be the production answer.
- **Real feature store and model artifacts.** Models are retrained on demand rather than serialised to a registry with proper promotion/rollback.
- **Per-prediction explanations.** Permutation importance is global. SHAP would give per-row attribution — worth adding, but only if actually implemented rather than labelled.
- **Authentication and multi-tenancy.** There's no auth layer; every deployment is single-tenant by design. Row-level isolation would be the first requirement for real use.

---

## Limitations

Stated plainly, because knowing the boundaries is part of the engineering.

| Area | Limitation |
|---|---|
| **Scale** | Analytics run in pandas, in-process. Datasets are capped at 500k rows and must fit in memory. Beyond a few million rows this needs DuckDB or a warehouse. |
| **AI** | The reasoning engine is deterministic. It answers the question types it has query plans for — it is not open-ended conversation. No LLM is called in this deployment. |
| **Forecasting** | Baseline statistical models only. No awareness of campaigns, pricing changes, launches or external signals. ~25% MAPE on daily demo revenue. |
| **Explainability** | Permutation importance is *global*. There is no per-prediction attribution (that would require SHAP). |
| **Funnel** | Derived from completed transactions, so upstream stages are behavioural cohorts, not CRM pipeline stages. Labelled as such in the API and UI. |
| **Real-time** | Batch processing of uploaded/stored datasets. No streaming ingestion. |
| **Auth** | No authentication or multi-tenancy. Single-tenant by design. |
| **Cloud** | Cloud-*ready*, not cloud-deployed. Docker and CI are real; the AWS/Azure/GCP topology is documented, not running. |
| **Migrations** | Schema is created via `create_all()`. Alembic would be required before real production rollout. |
| **Training** | Model training occupies a request thread (cached per data version). A job queue is the production answer. |

## Future Improvements

- Scheduled ingestion from Shopify / Salesforce / HubSpot connectors
- Alerting: push anomalies to Slack/email as the Autonomous Workflows card describes
- Cohort and LTV analysis
- What-if scenario modelling on the Decision Center
- Multi-currency support with FX normalisation
- PDF export of the executive report (CSV export is implemented today)

---

## Documentation

| Document | Contents |
|---|---|
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Request lifecycle, design decisions, the bugs that shaped them |
| [`docs/ML.md`](docs/ML.md) | Model choices, evaluation methodology, leakage prevention, honest limitations |
| [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) | Local / Docker / cloud modes, environment variables, operational notes |

## Author

Built as an end-to-end portfolio project covering data engineering, machine
learning, backend and frontend engineering, MLOps and DevOps.

Set your own identity before publishing:

```bash
git config user.name  "Your Name"
git config user.email "you@example.com"
```

## License

[MIT](LICENSE)
