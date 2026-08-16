"""Structured JSON logging + request timing middleware helpers."""

from __future__ import annotations

import json
import logging
import sys
import time
from collections import deque
from typing import Any

from .config import settings


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if hasattr(record, "extra_fields"):
            payload.update(record.extra_fields)  # type: ignore[attr-defined]
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload)


def configure_logging() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(settings.log_level.upper())
    for noisy in ("uvicorn.access",):
        logging.getLogger(noisy).handlers = [handler]
        logging.getLogger(noisy).propagate = False


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)


class RequestMetrics:
    """In-memory rolling API metrics powering the monitoring page.

    Deliberately bounded: a deque of the last N requests, no unbounded growth.
    In a real deployment this would be exported to Prometheus/CloudWatch.
    """

    def __init__(self, maxlen: int = 500) -> None:
        self._samples: deque[tuple[str, int, float]] = deque(maxlen=maxlen)
        self.started_at = time.time()

    def record(self, path: str, status: int, duration_ms: float) -> None:
        self._samples.append((path, status, duration_ms))

    def snapshot(self) -> dict[str, Any]:
        if not self._samples:
            return {
                "requests": 0,
                "avg_response_ms": 0.0,
                "p95_response_ms": 0.0,
                "error_rate": 0.0,
                "uptime_seconds": round(time.time() - self.started_at, 1),
            }
        durations = sorted(s[2] for s in self._samples)
        errors = sum(1 for s in self._samples if s[1] >= 500)
        idx = max(0, int(len(durations) * 0.95) - 1)
        return {
            "requests": len(self._samples),
            "avg_response_ms": round(sum(durations) / len(durations), 2),
            "p95_response_ms": round(durations[idx], 2),
            "error_rate": round(errors / len(self._samples), 4),
            "uptime_seconds": round(time.time() - self.started_at, 1),
        }


metrics = RequestMetrics()
