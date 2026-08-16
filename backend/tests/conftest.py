"""Shared test fixtures."""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.ingestion import process


@pytest.fixture(scope="session")
def synthetic_raw() -> pd.DataFrame:
    """A small, fully controlled dataset with known properties.

    Designed so assertions can be exact: 2 regions, 2 products, a clean
    doubling of revenue in the second half, and no missing values.
    """
    rows = []
    start = date(2024, 1, 1)
    for i in range(360):
        day = start + timedelta(days=i)
        # Second half has double the daily volume -> a known, checkable growth.
        n = 4 if i >= 180 else 2
        for j in range(n):
            region = "North" if j % 2 == 0 else "South"
            product = "Alpha" if j % 2 == 0 else "Beta"
            price = 100.0 if product == "Alpha" else 50.0
            rows.append(
                {
                    "order_id": f"O{i}-{j}",
                    "order_date": day.isoformat(),
                    "customer_id": f"C{(i * 3 + j) % 40}",
                    "customer_segment": "Enterprise" if j % 2 == 0 else "SMB",
                    "product_id": product[:3].upper(),
                    "product_name": product,
                    "category": "Software" if product == "Alpha" else "Hardware",
                    "region": region,
                    "country": "United States",
                    "channel": "Direct Sales",
                    "quantity": 2,
                    "unit_price": price,
                    "revenue": price * 2,
                    "cost": price,
                    "profit": price,
                }
            )
    return pd.DataFrame(rows)


@pytest.fixture(scope="session")
def clean_df(synthetic_raw: pd.DataFrame) -> pd.DataFrame:
    df, _ = process(synthetic_raw.copy())
    return df


@pytest.fixture(scope="session")
def demo_df() -> pd.DataFrame:
    """The real demo dataset, when present."""
    path = Path(__file__).resolve().parents[2] / "data" / "demo" / "sales_demo.csv"
    if not path.exists():
        pytest.skip("demo dataset not generated")
    raw = pd.read_csv(path)
    df, _ = process(raw)
    return df


@pytest.fixture(scope="module")
def client():
    from app.main import app
    from fastapi.testclient import TestClient

    with TestClient(app) as c:
        yield c
