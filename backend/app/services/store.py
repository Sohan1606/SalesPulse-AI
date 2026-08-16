"""Dataset registry: persistence + in-process DataFrame cache.

Layering (mirrors the production design in the README):
  * SQLAlchemy tables hold *metadata* (dataset registry, model registry).
  * Row-level processed data is persisted as Parquet/CSV in the data volume
    (object storage in cloud deployments) and cached in-process for analytics.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime
from typing import Any

import pandas as pd
from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    Float,
    Integer,
    String,
    Text,
    create_engine,
    select,
)
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from ..core.config import settings
from ..core.logging import get_logger

log = get_logger(__name__)


class Base(DeclarativeBase):
    pass


class DatasetRecord(Base):
    __tablename__ = "datasets"

    id = Column(String(64), primary_key=True)
    name = Column(String(255), nullable=False)
    source = Column(String(32), nullable=False, default="upload")  # demo | upload
    created_at = Column(DateTime, default=lambda: datetime.now(UTC))
    rows = Column(Integer, nullable=False, default=0)
    columns = Column(Integer, nullable=False, default=0)
    data_version = Column(String(32), nullable=False, default="")
    quality_score = Column(Float, nullable=False, default=0.0)
    date_start = Column(String(32), default="")
    date_end = Column(String(32), default="")
    total_revenue = Column(Float, default=0.0)
    report = Column(JSON, default=dict)
    storage_path = Column(Text, default="")


class ModelRecord(Base):
    __tablename__ = "model_runs"

    id = Column(String(64), primary_key=True)
    dataset_id = Column(String(64), nullable=False)
    name = Column(String(128), nullable=False)
    task = Column(String(64), nullable=False)
    algorithm = Column(String(128), nullable=False)
    version = Column(String(32), nullable=False)
    data_version = Column(String(32), nullable=False, default="")
    trained_at = Column(DateTime, default=lambda: datetime.now(UTC))
    train_rows = Column(Integer, default=0)
    metrics = Column(JSON, default=dict)
    params = Column(JSON, default=dict)
    feature_importance = Column(JSON, default=list)
    status = Column(String(32), default="ready")
    notes = Column(Text, default="")


_engine = create_engine(
    settings.database_url,
    connect_args={"check_same_thread": False} if settings.database_url.startswith("sqlite") else {},
    future=True,
)
SessionLocal = sessionmaker(bind=_engine, expire_on_commit=False, future=True)


def init_db() -> None:
    Base.metadata.create_all(_engine)


def get_session() -> Session:
    return SessionLocal()


class DatasetStore:
    """Thread-safe cache of processed DataFrames keyed by dataset id."""

    def __init__(self) -> None:
        self._frames: dict[str, pd.DataFrame] = {}
        self._lock = threading.RLock()
        self._active: str | None = None

    # -- frame cache ----------------------------------------------------
    def put(self, dataset_id: str, df: pd.DataFrame) -> None:
        with self._lock:
            self._frames[dataset_id] = df
            self._active = dataset_id

    def get(self, dataset_id: str) -> pd.DataFrame | None:
        with self._lock:
            df = self._frames.get(dataset_id)
        if df is not None:
            return df
        return self._load_from_disk(dataset_id)

    def _load_from_disk(self, dataset_id: str) -> pd.DataFrame | None:
        with get_session() as s:
            rec = s.get(DatasetRecord, dataset_id)
        if not rec or not rec.storage_path:
            return None
        path = settings.artifact_dir / rec.storage_path
        if not path.exists():
            return None
        try:
            df = pd.read_parquet(path) if path.suffix == ".parquet" else pd.read_csv(path, parse_dates=["order_date"])
            with self._lock:
                self._frames[dataset_id] = df
            return df
        except Exception:
            log.exception("failed to reload dataset from disk")
            return None

    def persist(self, dataset_id: str, df: pd.DataFrame) -> str:
        """Write processed rows to the data volume. Parquet when available."""
        try:
            rel = f"{dataset_id}.parquet"
            df.to_parquet(settings.artifact_dir / rel, index=False)
        except Exception:
            rel = f"{dataset_id}.csv"
            df.to_csv(settings.artifact_dir / rel, index=False)
        return rel

    @property
    def active_id(self) -> str | None:
        with self._lock:
            if self._active:
                return self._active
        with get_session() as s:
            rec = s.execute(select(DatasetRecord).order_by(DatasetRecord.created_at.desc())).scalars().first()
        if rec:
            with self._lock:
                self._active = rec.id
            return rec.id
        return None

    def set_active(self, dataset_id: str) -> None:
        with self._lock:
            self._active = dataset_id

    def list_datasets(self) -> list[dict[str, Any]]:
        with get_session() as s:
            recs = s.execute(select(DatasetRecord).order_by(DatasetRecord.created_at.desc())).scalars().all()
        active = self.active_id
        return [
            {
                "id": r.id,
                "name": r.name,
                "source": r.source,
                "rows": r.rows,
                "columns": r.columns,
                "data_version": r.data_version,
                "quality_score": r.quality_score,
                "date_start": r.date_start,
                "date_end": r.date_end,
                "total_revenue": r.total_revenue,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "is_active": r.id == active,
            }
            for r in recs
        ]

    def get_record(self, dataset_id: str) -> DatasetRecord | None:
        with get_session() as s:
            return s.get(DatasetRecord, dataset_id)

    def delete(self, dataset_id: str) -> bool:
        with get_session() as s:
            rec = s.get(DatasetRecord, dataset_id)
            if not rec:
                return False
            if rec.storage_path:
                p = settings.artifact_dir / rec.storage_path
                if p.exists():
                    p.unlink()
            s.delete(rec)
            s.commit()
        with self._lock:
            self._frames.pop(dataset_id, None)
            if self._active == dataset_id:
                self._active = None
        return True


store = DatasetStore()
