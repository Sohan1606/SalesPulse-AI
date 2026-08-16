"""Data ingestion, dataset management and export endpoints."""

from __future__ import annotations

import io
from datetime import UTC, datetime
from typing import Annotated, Any

import pandas as pd
from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse

from ...ai.context import build_context
from ...ai.decisions import build_decisions
from ...ai.insights import generate_insights
from ...analytics import engine as E
from ...api.route_class import SanitizingRoute
from ...core.config import settings
from ...core.logging import get_logger
from ...services.datasets import (
    DEMO_ID,
    DatasetNotFound,
    ensure_demo_dataset,
    get_report,
    register_dataframe,
    resolve_dataset,
)
from ...services.ingestion import IngestionError, load_dataframe, process, safe_dataset_name
from ...services.store import store

log = get_logger(__name__)
router = APIRouter(prefix="/data", tags=["data"], route_class=SanitizingRoute)


@router.get("/datasets")
def list_datasets() -> dict[str, Any]:
    return {"datasets": store.list_datasets(), "active_id": store.active_id}


@router.post("/upload")
async def upload(file: Annotated[UploadFile, File(...)]) -> dict[str, Any]:
    """Validate and ingest a CSV upload."""
    filename = file.filename or "upload.csv"
    suffix = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if suffix not in settings.allowed_extensions:
        raise HTTPException(
            status_code=415,
            detail=f"Unsupported file type '{suffix or 'unknown'}'. Upload a CSV file.",
        )

    # Stream-read with a hard size cap so a large upload cannot exhaust memory.
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > settings.max_upload_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"File exceeds the {settings.max_upload_mb} MB limit.",
            )
        chunks.append(chunk)
    content = b"".join(chunks)
    if not content:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")

    try:
        df_raw = load_dataframe(content, filename)
        if len(df_raw) > settings.max_rows:
            raise HTTPException(
                status_code=413,
                detail=f"Dataset has {len(df_raw):,} rows; the limit is {settings.max_rows:,}.",
            )
        df, report = process(df_raw)
    except IngestionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        log.exception("upload processing failed")
        raise HTTPException(
            status_code=500,
            detail="Something went wrong while processing this dataset. Check that it is a valid CSV.",
        ) from exc

    ds_id = register_dataframe(df, report.as_dict(), safe_dataset_name(filename), "upload")
    rec = store.get_record(ds_id)
    return {
        "dataset": {
            "id": ds_id,
            "name": rec.name,
            "source": rec.source,
            "rows": rec.rows,
            "columns": rec.columns,
            "data_version": rec.data_version,
            "quality_score": rec.quality_score,
            "date_start": rec.date_start,
            "date_end": rec.date_end,
            "total_revenue": rec.total_revenue,
            "created_at": rec.created_at.isoformat() if rec.created_at else None,
            "is_active": True,
        },
        "report": report.as_dict(),
    }


@router.post("/demo")
def load_demo() -> dict[str, Any]:
    ds_id = ensure_demo_dataset()
    if not ds_id:
        raise HTTPException(status_code=503, detail="The demo dataset is not available on this deployment.")
    store.set_active(ds_id)
    rec = store.get_record(ds_id)
    return {
        "dataset_id": ds_id,
        "name": rec.name if rec else "Demo",
        "rows": rec.rows if rec else 0,
        "message": "Demo dataset activated.",
    }


@router.post("/activate/{dataset_id}")
def activate(dataset_id: str) -> dict[str, Any]:
    if store.get(dataset_id) is None:
        raise HTTPException(status_code=404, detail=f"Dataset '{dataset_id}' not found.")
    store.set_active(dataset_id)
    return {"dataset_id": dataset_id, "active": True}


@router.delete("/datasets/{dataset_id}")
def delete_dataset(dataset_id: str) -> dict[str, Any]:
    if dataset_id == DEMO_ID:
        raise HTTPException(status_code=400, detail="The demo dataset cannot be deleted.")
    if not store.delete(dataset_id):
        raise HTTPException(status_code=404, detail=f"Dataset '{dataset_id}' not found.")
    return {"deleted": dataset_id}


@router.get("/quality")
def quality(dataset_id: str | None = None) -> dict[str, Any]:
    try:
        ds_id, df = resolve_dataset(dataset_id)
    except DatasetNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    report = get_report(ds_id)
    rec = store.get_record(ds_id)
    return {
        "dataset_id": ds_id,
        "name": rec.name if rec else "",
        "rows": len(df),
        "columns": len(df.columns),
        "quality_score": report.get("quality_score", 0.0),
        "breakdown": report.get("quality_breakdown", {}),
        "report": report,
        "schema": [
            {
                "column": c,
                "dtype": str(df[c].dtype),
                "missing": int(df[c].isna().sum()),
                "unique": int(df[c].nunique()) if df[c].nunique() < 10000 else None,
            }
            for c in df.columns
        ],
        "date_bounds": E.date_bounds(df),
    }


@router.get("/preview")
def preview(
    dataset_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 25,
) -> dict[str, Any]:
    try:
        ds_id, df = resolve_dataset(dataset_id)
    except DatasetNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    head = df.head(limit).copy()
    head["order_date"] = pd.to_datetime(head["order_date"]).dt.strftime("%Y-%m-%d")
    return {
        "dataset_id": ds_id,
        "columns": [str(c) for c in head.columns],
        "rows": head.where(pd.notna(head), None).to_dict(orient="records"),
        "total_rows": len(df),
    }


@router.get("/export")
def export(
    dataset_id: str | None = None,
    kind: Annotated[str, Query(pattern="^(summary|orders|insights)$")] = "summary",
    window: Annotated[int | None, Query(ge=1, le=3650)] = 90,
) -> StreamingResponse:
    """Export analytics as CSV."""
    try:
        _ds_id, df = resolve_dataset(dataset_id)
    except DatasetNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    buf = io.StringIO()
    stamp = datetime.now(UTC).strftime("%Y%m%d")

    if kind == "orders":
        period, _ = E.resolve_period(df, window, None)
        out = E.slice_period(df, period).copy()
        out["order_date"] = pd.to_datetime(out["order_date"]).dt.strftime("%Y-%m-%d")
        out.to_csv(buf, index=False)
        name = f"salespulse_orders_{stamp}.csv"
    elif kind == "insights":
        ctx = build_context(df, window)
        rows = [
            {
                "rank": i.get("rank"),
                "category": i["category"],
                "severity": i["severity"],
                "title": i["title"],
                "observation": i["observation"],
                "interpretation": i["interpretation"],
                "recommended_action": i["action"],
                "confidence": i["confidence"],
                "basis": i["basis"],
                "evidence": " | ".join(f"{e['label']}: {e['value']}" for e in i.get("evidence", [])),
            }
            for i in generate_insights(ctx, limit=20)
        ]
        pd.DataFrame(rows or [{"message": "No insights generated"}]).to_csv(buf, index=False)
        name = f"salespulse_insights_{stamp}.csv"
    else:
        ctx = build_context(df, window)
        sections: list[dict[str, Any]] = [
            {"section": "Period", "metric": "Start", "value": ctx.period["start"]},
            {"section": "Period", "metric": "End", "value": ctx.period["end"]},
            {
                "section": "Period",
                "metric": "Compared with",
                "value": f"{ctx.previous_period['start']} to {ctx.previous_period['end']}",
            },
        ]
        for k, v in ctx.totals.items():
            sections.append({"section": "Totals", "metric": k, "value": v})
        for k, v in ctx.deltas.items():
            sections.append({"section": "Change vs previous (%)", "metric": k, "value": v})
        for dim, rows_ in ctx.dimensions.items():
            for r in rows_[:10]:
                sections.append(
                    {
                        "section": f"By {dim}",
                        "metric": r["name"],
                        "value": f"revenue={r['revenue']}, share={r['share_pct']}%, growth={r['growth_pct']}%",
                    }
                )
        for i in generate_insights(ctx, limit=10):
            sections.append({"section": "Insight", "metric": i["title"], "value": i["action"]})
        for d in build_decisions(generate_insights(ctx, limit=12), ctx):
            sections.append(
                {
                    "section": "Decision",
                    "metric": d["headline"],
                    "value": f"{d['decision']} (confidence {d['confidence']}%, impact +{d['expected_impact']['value_pct']}%, risk {d['risk']})",
                }
            )
        pd.DataFrame(sections).to_csv(buf, index=False)
        name = f"salespulse_summary_{stamp}.csv"

    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
