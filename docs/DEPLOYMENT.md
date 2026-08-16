# Deployment Guide

Three clearly separated modes. Only the first two have been executed; the third
is a documented target architecture, not a claim of a live deployment.

| Mode | Status |
|---|---|
| Local development | ✅ Verified working |
| Docker | ⚙️ Configured and statically validated; built + smoke-tested by CI. **Not** built on the development machine (Docker unavailable there). |
| Cloud (AWS / Azure / GCP) | 📋 Architecture documented. **Not deployed.** |

---

## 1. Local Development

**Requirements:** Python 3.12+

```bash
python -m venv .venv
source .venv/bin/activate                    # Windows: .venv\Scripts\Activate.ps1
pip install -r backend/requirements.txt

python scripts/generate_demo_data.py         # deterministic demo dataset

cd backend
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

- Application: <http://127.0.0.1:8000>
- API docs: <http://127.0.0.1:8000/api/docs>
- Health: <http://127.0.0.1:8000/api/v1/health>

The FastAPI process serves both the API and the frontend, so there is no
separate frontend build or dev server.

---

## 2. Docker

```bash
# API + frontend, SQLite-backed  ->  http://localhost:8000
docker compose up --build

# PostgreSQL instead of SQLite
docker compose --profile postgres up --build

# With an nginx edge tier  ->  http://localhost:8080
docker compose --profile edge up --build
```

### Image design

- **Multi-stage build** — dependencies compile in a builder stage and are
  discarded from the runtime layer.
- **Non-root user** (`uid 10001`).
- **`HEALTHCHECK`** against `/api/v1/health`, so orchestrators can detect a
  wedged container.
- `.dockerignore` excludes `.git`, caches, virtualenvs, screenshots and `.env`.

### Persistence

The `salespulse-data` named volume holds the SQLite database and processed
Parquet/CSV artifacts. Remove it to reset to a clean demo state:

```bash
docker compose down -v
```

### Verification status

Docker was **not available** in the environment where this project was built, so
`docker compose up` was not executed locally. What *was* done:

- every `COPY` source path validated to exist
- `docker-compose.yml` and the CI workflow parsed as valid YAML
- secret scan across all Docker configuration
- the CI `docker` job performs the real build, boots the container, and fails
  the pipeline if `/api/v1/health` or `/api/v1/analytics/overview` does not
  respond

---

## 3. Cloud Architecture (target, not deployed)

```
                    ┌──────────────┐
   Users ─────────► │     CDN      │  CloudFront / Front Door / Cloud CDN
                    └──────┬───────┘
                           │
              ┌────────────┴────────────┐
              ▼                         ▼
     ┌─────────────────┐      ┌──────────────────┐
     │ Static frontend │      │  Load balancer   │
     │ S3 / Blob / GCS │      └────────┬─────────┘
     └─────────────────┘               │
                                       ▼
                          ┌────────────────────────┐
                          │  FastAPI containers    │
                          │  ECS Fargate /         │
                          │  Container Apps /      │
                          │  Cloud Run             │
                          └───┬───────────┬────────┘
                              │           │
              ┌───────────────┘           └──────────────┐
              ▼                                          ▼
   ┌────────────────────┐                    ┌────────────────────┐
   │    PostgreSQL      │                    │  Object storage    │
   │ RDS / Flexible /   │                    │  processed data +  │
   │ Cloud SQL          │                    │  model artifacts   │
   └────────────────────┘                    └────────────────────┘
                              │
                              ▼
                    ┌────────────────────┐
                    │    Monitoring      │
                    │ CloudWatch /       │
                    │ Monitor / Logging  │
                    └────────────────────┘
```

### What already makes this portable

| Requirement | Status |
|---|---|
| Environment-driven config | ✅ No hardcoded hosts, paths or credentials |
| Swappable database | ✅ `DATABASE_URL` switches SQLite → PostgreSQL with no code change |
| Externalised storage | ✅ Processed datasets written through a storage helper |
| Stateless app tier | ✅ Only an in-process dataset cache; scales horizontally |
| Container health probe | ✅ `/api/v1/health` |
| Structured logs | ✅ JSON to stdout, ready for any aggregator |
| Startup misconfiguration warnings | ✅ Warns on wildcard CORS / SQLite in production |

### What would still be required

1. **Database migrations.** Tables are created with `Base.metadata.create_all()`,
   which is fine for a single-service app but should become Alembic migrations
   before a real production rollout.
2. **Object storage adapter.** `store.persist()` writes to a local directory;
   an S3/Blob/GCS backend would slot in behind the same interface.
3. **Secret management.** `LLM_API_KEY` and `DATABASE_URL` should come from
   Secrets Manager / Key Vault / Secret Manager rather than environment files.
4. **Authentication.** There is no auth layer — every deployment is
   single-tenant by design. Row-level isolation is the first requirement for
   multi-tenant use.
5. **Async training.** Model training currently occupies a request thread
   (cached, but still). A job queue would be the production answer.

---

## 4. Environment Variables

Copy `.env.example` to `.env`. `.env` is gitignored and must never be committed.

| Variable | Default | Notes |
|---|---|---|
| `ENVIRONMENT` | `development` | Set to `production` to enable startup config warnings |
| `LOG_LEVEL` | `INFO` | |
| `DATABASE_URL` | `sqlite:///./data/salespulse.db` | Use `postgresql+psycopg://…` in production |
| `MAX_UPLOAD_MB` | `25` | Enforced while streaming, before parsing |
| `MAX_ROWS` | `500000` | Row cap per dataset |
| `CORS_ORIGINS` | `*` | Set an explicit list if the frontend is on another domain |
| `LLM_PROVIDER` | `deterministic` | `deterministic` or `openai` |
| `LLM_API_KEY` | *(unset)* | Only needed when `LLM_PROVIDER=openai` |
| `LLM_MODEL` | `gpt-4o-mini` | |

In production the app logs a warning when `CORS_ORIGINS` is `*` or
`DATABASE_URL` still points at SQLite.

---

## 5. Operational Notes

**Health checks**

```bash
curl http://localhost:8000/api/v1/health      # component status
curl http://localhost:8000/api/v1/monitoring  # latency, error rate, pipeline state
```

**Scaling.** The app tier is stateless apart from an in-process DataFrame cache.
Running multiple replicas means each holds its own cache — correct but
memory-duplicated. A shared cache (Redis) or a warehouse-backed analytics layer
would be the next step.

**Resource sizing.** Analytics run in pandas, so memory scales with dataset
size. The 75k-row demo uses well under 512 MB. Budget roughly 1 GB per replica
for datasets in the low hundreds of thousands of rows, and move aggregation into
DuckDB or a warehouse beyond that.

**Resetting demo state**

```bash
rm -f data/salespulse.db && rm -rf data/artifacts/* data/uploads/*
# the demo dataset reloads automatically on next startup
```
