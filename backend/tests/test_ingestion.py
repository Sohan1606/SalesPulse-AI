"""Ingestion: schema mapping, cleaning, validation and quality scoring."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pandas as pd
import pytest
from app.services.ingestion import (
    IngestionError,
    load_dataframe,
    map_columns,
    process,
    quality_score,
    safe_dataset_name,
)


class TestColumnMapping:
    def test_maps_canonical_names(self):
        mapping, unmapped = map_columns(["order_date", "revenue", "region"])
        assert mapping["order_date"] == "order_date"
        assert mapping["revenue"] == "revenue"
        assert unmapped == []

    def test_maps_common_aliases(self):
        mapping, _ = map_columns(["Invoice Date", "Sales Amount", "Qty", "CustomerID", "Ship Country", "Item Name"])
        assert mapping["Invoice Date"] == "order_date"
        assert mapping["Sales Amount"] == "revenue"
        assert mapping["Qty"] == "quantity"
        assert mapping["CustomerID"] == "customer_id"
        assert mapping["Ship Country"] == "country"
        assert mapping["Item Name"] == "product_name"

    def test_reports_unmapped_columns(self):
        _, unmapped = map_columns(["order_date", "revenue", "internal_hash_xyz"])
        assert "internal_hash_xyz" in unmapped

    def test_one_source_column_per_canonical_field(self):
        mapping, _ = map_columns(["date", "order_date", "revenue"])
        # Only one column may claim `order_date`.
        assert list(mapping.values()).count("order_date") == 1


class TestValidation:
    def test_rejects_missing_date_column(self):
        df = pd.DataFrame({"revenue": [10.0], "product_name": ["A"]})
        with pytest.raises(IngestionError, match="date column"):
            process(df)

    def test_rejects_missing_revenue_signal(self):
        df = pd.DataFrame({"order_date": ["2024-01-01"], "region": ["North"]})
        with pytest.raises(IngestionError, match="revenue"):
            process(df)

    def test_rejects_empty_file(self):
        with pytest.raises(IngestionError):
            load_dataframe(b"")

    def test_rejects_unparseable_csv(self):
        with pytest.raises(IngestionError):
            load_dataframe(b"\x00\x01\x02\x03binary-garbage")


class TestCleaning:
    def test_parses_currency_strings(self):
        df = pd.DataFrame(
            {
                "order_date": ["2024-01-01", "2024-01-02"],
                "revenue": ["$1,200.50", "(250.00)"],
                "product": ["A", "B"],
            }
        )
        clean, _report = process(df)
        # "(250.00)" is an accounting negative and must be excluded.
        assert len(clean) == 1
        assert clean["revenue"].iloc[0] == pytest.approx(1200.50)

    def test_drops_unparseable_dates(self):
        df = pd.DataFrame(
            {
                "order_date": ["2024-01-01", "not-a-date", "2024-01-03"],
                "revenue": [100.0, 200.0, 300.0],
            }
        )
        clean, report = process(df)
        assert len(clean) == 2
        assert report.invalid_dates_dropped == 1

    def test_removes_true_duplicates(self):
        df = pd.DataFrame(
            {
                "order_id": ["A1", "A1", "A2"],
                "order_date": ["2024-01-01"] * 3,
                "customer_id": ["C1", "C1", "C2"],
                "product_id": ["P1", "P1", "P2"],
                "revenue": [100.0, 100.0, 200.0],
                "quantity": [1, 1, 2],
            }
        )
        clean, report = process(df)
        assert report.duplicates_removed == 1
        assert len(clean) == 2

    def test_synthetic_order_id_does_not_mask_duplicates(self):
        """Regression: a row-index order_id made every row unique."""
        df = pd.DataFrame(
            {
                "order_date": ["2024-01-01", "2024-01-01"],
                "product_name": ["Widget", "Widget"],
                "revenue": [100.0, 100.0],
                "quantity": [1, 1],
            }
        )
        clean, report = process(df)
        assert report.duplicates_removed == 1
        assert len(clean) == 1

    def test_derives_revenue_from_price_and_quantity(self):
        df = pd.DataFrame(
            {
                "order_date": ["2024-01-01"],
                "unit_price": [25.0],
                "quantity": [4],
            }
        )
        clean, report = process(df)
        assert clean["revenue"].iloc[0] == pytest.approx(100.0)
        assert any("revenue" in d for d in report.derived_columns)

    def test_derives_profit_from_cost(self):
        df = pd.DataFrame(
            {
                "order_date": ["2024-01-01"],
                "revenue": [100.0],
                "cost": [60.0],
            }
        )
        clean, _ = process(df)
        assert clean["profit"].iloc[0] == pytest.approx(40.0)

    def test_excludes_non_positive_revenue(self):
        df = pd.DataFrame(
            {
                "order_date": ["2024-01-01"] * 3,
                "revenue": [100.0, 0.0, -50.0],
                "product_name": ["A", "B", "C"],
            }
        )
        clean, _ = process(df)
        assert len(clean) == 1

    def test_adds_calendar_features(self):
        df = pd.DataFrame({"order_date": ["2024-01-06"], "revenue": [100.0]})
        clean, _ = process(df)
        for col in ("year", "month", "week", "day_of_week", "is_weekend"):
            assert col in clean.columns
        assert bool(clean["is_weekend"].iloc[0]) is True  # 2024-01-06 is a Saturday


class TestQualityScore:
    def test_perfect_data_scores_100(self, synthetic_raw):
        _, report = process(synthetic_raw.copy())
        assert report.quality_score == pytest.approx(100.0, abs=0.5)

    def test_messy_data_scores_lower(self):
        df = pd.DataFrame(
            {
                "order_date": ["2024-01-01", "bad", "2024-01-01", "2024-01-02"],
                "revenue": ["100", "200", "100", "$x"],
                "product_name": ["A", "B", "A", "C"],
                "quantity": [1, 1, 1, 1],
            }
        )
        _, report = process(df)
        assert report.quality_score < 100.0
        assert report.invalid_dates_dropped >= 1

    def test_score_is_bounded(self, clean_df):
        from app.services.ingestion import IngestionReport

        report = IngestionReport(rows_in=len(clean_df))
        score, _ = quality_score(report, clean_df)
        assert 0.0 <= score <= 100.0


def test_pipeline_is_documented(synthetic_raw):
    """Every run must explain what it did to the data."""
    _, report = process(synthetic_raw.copy())
    stages = {t["stage"] for t in report.transformations}
    assert {"map_columns", "parse_dates", "feature_engineering"} <= stages


class TestFilenameSanitisation:
    """Uploaded filenames are attacker-controlled and must never be stored raw."""

    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("sales_2024.csv", "sales_2024"),
            ("../../../etc/passwd.csv", "passwd"),
            ("..\\..\\windows\\system32.csv", "system32"),
            ("<img src=x onerror=alert(1)>.csv", "img srcx onerroralert1"),
            ("Q1 Report (final).csv", "Q1 Report final"),
            ("", "Uploaded dataset"),
            ("...csv", "Uploaded dataset"),  # base is ".." -> strips to empty
            ("../..", "Uploaded dataset"),
        ],
    )
    def test_sanitises_untrusted_filenames(self, raw, expected):
        assert safe_dataset_name(raw) == expected

    def test_never_returns_path_separators(self):
        for raw in ("a/b/c.csv", "a\\b\\c.csv", "../../x.csv"):
            out = safe_dataset_name(raw)
            assert "/" not in out and "\\" not in out

    def test_never_returns_html_control_characters(self):
        out = safe_dataset_name("<script>alert('x')</script>.csv")
        assert "<" not in out and ">" not in out and "'" not in out

    def test_length_is_bounded(self):
        assert len(safe_dataset_name("a" * 500 + ".csv")) <= 80


class TestDemoDataReproducibility:
    """The demo dataset is advertised as deterministic, so it must actually be.

    Python randomises str.__hash__ per process (PYTHONHASHSEED), so any use of
    the builtin hash() when generating IDs silently breaks reproducibility.
    """

    def test_product_sku_is_stable_across_processes(self):
        import subprocess
        import sys

        code = (
            "import sys; sys.path.insert(0, 'scripts');"
            "from generate_demo_data import product_sku;"
            "print(product_sku('Atlas Analytics Suite'))"
        )
        root = Path(__file__).resolve().parents[2]
        outputs = set()
        for seed in ("0", "1", "12345"):
            env = {**os.environ, "PYTHONHASHSEED": seed}
            result = subprocess.run(
                [sys.executable, "-c", code],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            outputs.add(result.stdout.strip())
        assert len(outputs) == 1, f"SKU changed across hash seeds: {outputs}"

    def test_product_sku_format(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
        from generate_demo_data import product_sku

        sku = product_sku("Atlas Analytics Suite")
        assert sku.startswith("SKU-")
        assert 1000 <= int(sku.split("-")[1]) < 10000
