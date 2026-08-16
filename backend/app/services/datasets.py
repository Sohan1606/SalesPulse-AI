"""Dataset lifecycle: registration, demo bootstrap, retrieval helpers."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from ..core.config import settings
from ..core.logging import get_logger
from .ingestion import IngestionError, dataset_fingerprint, load_dataframe, process
from .store import DatasetRecord, get_session, store

log = get_logger(__name__)

DEMO_ID = "demo-sales"


class DatasetNotFound(Exception):
    pass


def register_dataframe(
    df: pd.DataFrame,
    report: dict[str, Any],
    name: str,
    source: str,
    dataset_id: str | None = None,
) -> str:
    dataset_id = dataset_id or f"ds-{uuid.uuid4().hex[:10]}"
    version = dataset_fingerprint(df)
    path = store.persist(dataset_id, df)

    with get_session() as s:
        s.merge(
            DatasetRecord(
                id=dataset_id,
                name=name,
                source=source,
                created_at=datetime.now(UTC),
                rows=len(df),
                columns=len(df.columns),
                data_version=version,
                quality_score=float(report.get("quality_score", 0.0)),
                date_start=str(pd.Timestamp(df["order_date"].min()).date()),
                date_end=str(pd.Timestamp(df["order_date"].max()).date()),
                total_revenue=float(df["revenue"].sum()),
                report=report,
                storage_path=path,
            )
        )
        s.commit()
    store.put(dataset_id, df)
    log.info("dataset registered", extra={"extra_fields": {"id": dataset_id, "rows": len(df), "source": source}})
    return dataset_id


def ensure_demo_dataset() -> str | None:
    """Load the bundled demo dataset on first boot so the app is never empty."""
    existing = store.get_record(DEMO_ID)
    if existing and store.get(DEMO_ID) is not None:
        return DEMO_ID

    demo_path: Path = settings.demo_dir / "sales_demo.csv"
    if not demo_path.exists():
        log.warning("demo dataset file missing", extra={"extra_fields": {"path": str(demo_path)}})
        return None
    try:
        df_raw = load_dataframe(demo_path.read_bytes(), demo_path.name)
        df, report = process(df_raw)
        register_dataframe(df, report.as_dict(), "Demo — Global SaaS Sales", "demo", DEMO_ID)
        return DEMO_ID
    except IngestionError:
        log.exception("failed to load demo dataset")
        return None


def resolve_dataset(dataset_id: str | None = None) -> tuple[str, pd.DataFrame]:
    """Return (id, dataframe) for the requested or active dataset."""
    target = dataset_id or store.active_id
    if not target:
        target = ensure_demo_dataset()
    if not target:
        raise DatasetNotFound("No dataset is loaded.")
    df = store.get(target)
    if df is None:
        raise DatasetNotFound(f"Dataset '{target}' could not be loaded.")
    if dataset_id:
        store.set_active(dataset_id)
    return target, df


def get_report(dataset_id: str) -> dict[str, Any]:
    rec = store.get_record(dataset_id)
    if not rec:
        raise DatasetNotFound(f"Dataset '{dataset_id}' not found.")
    return rec.report or {}
