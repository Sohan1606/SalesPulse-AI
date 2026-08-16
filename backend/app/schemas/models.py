"""Pydantic request/response schemas."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator


class HealthResponse(BaseModel):
    status: str
    version: str
    environment: str
    components: dict[str, Any]
    metrics: dict[str, Any]
    timestamp: str


class ErrorResponse(BaseModel):
    error: str
    detail: str
    code: str = "error"
    hint: str | None = None


class DatasetSummary(BaseModel):
    id: str
    name: str
    source: str
    rows: int
    columns: int
    data_version: str
    quality_score: float
    date_start: str
    date_end: str
    total_revenue: float
    created_at: str | None
    is_active: bool


class UploadResponse(BaseModel):
    dataset: DatasetSummary
    report: dict[str, Any]


class FilterParams(BaseModel):
    """Shared analytics filters. All optional; unknown values are ignored."""

    window: int | None = Field(default=90, ge=1, le=3650)
    start: str | None = None
    end: str | None = None
    region: str | None = None
    country: str | None = None
    category: str | None = None
    product: str | None = None
    segment: str | None = None
    channel: str | None = None

    def as_filters(self) -> dict[str, Any]:
        return {k: v for k, v in self.model_dump().items() if k != "window" and v not in (None, "", "all")}


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    window: int | None = Field(default=90, ge=1, le=3650)
    dataset_id: str | None = None
    filters: dict[str, Any] | None = None

    @field_validator("question")
    @classmethod
    def strip_question(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Question cannot be empty.")
        return v


class AskResponse(BaseModel):
    answer: str
    evidence: list[dict[str, Any]]
    action: str | None
    intent: str
    confidence: str
    engine: str
    followups: list[str]
    references: list[str]
    generated_at: str
