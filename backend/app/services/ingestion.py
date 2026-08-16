"""CSV ingestion: adaptive schema mapping, validation, cleaning, quality scoring.

Pipeline stages (each one is reported back to the user so the transformation
is never a black box):

    parse -> map columns -> coerce types -> validate -> clean -> derive -> profile
"""

from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from ..core.logging import get_logger

log = get_logger(__name__)

# Canonical internal schema. Each canonical field lists accepted aliases
# (normalised: lowercase, non-alphanumerics stripped).
SCHEMA_ALIASES: dict[str, list[str]] = {
    "order_id": ["orderid", "order", "orderno", "ordernumber", "invoiceid", "invoiceno", "transactionid", "id"],
    "order_date": [
        "orderdate",
        "date",
        "orderdatetime",
        "invoicedate",
        "transactiondate",
        "purchasedate",
        "createdat",
        "day",
    ],
    "customer_id": ["customerid", "customer", "clientid", "accountid", "custid", "buyerid"],
    "customer_segment": ["customersegment", "segment", "customertype", "accounttype", "tier", "clientsegment"],
    "product_id": ["productid", "sku", "itemid", "itemcode", "productcode"],
    "product_name": ["productname", "product", "item", "itemname", "description", "productdescription"],
    "category": ["category", "productcategory", "producttype", "itemcategory", "department", "family"],
    "region": ["region", "salesregion", "territory", "area", "zone", "market"],
    "country": ["country", "countryname", "nation", "shipcountry"],
    "channel": ["channel", "saleschannel", "orderchannel", "source", "medium"],
    "quantity": ["quantity", "qty", "units", "unitssold", "itemcount", "volume"],
    "unit_price": ["unitprice", "price", "priceperunit", "rate", "listprice", "sellingprice"],
    "revenue": [
        "revenue",
        "sales",
        "amount",
        "totalamount",
        "total",
        "totalsales",
        "grosssales",
        "linetotal",
        "netsales",
        "turnover",
    ],
    "cost": ["cost", "cogs", "costofgoods", "unitcost", "totalcost", "expense"],
    "profit": ["profit", "margin", "grossprofit", "netprofit", "income"],
    "discount": ["discount", "discountamount", "discountpct", "discountrate"],
}

REQUIRED = ("order_date",)
# At least one monetary signal is needed to compute anything meaningful.
MONETARY = ("revenue", "unit_price")

MAX_PREVIEW_ROWS = 8


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name).strip().lower())


class IngestionError(Exception):
    """Raised for user-correctable dataset problems (mapped to HTTP 422)."""


def safe_dataset_name(filename: str) -> str:
    """Derive a safe display name from an untrusted upload filename.

    Uploaded filenames are attacker-controlled. Even though storage paths use
    server-generated IDs (never the filename) and the frontend escapes all
    output, the raw value should never be persisted: defence in depth against
    traversal-looking strings and HTML/script payloads leaking into any future
    consumer (exports, logs, a different client).
    """
    # Discard any directory component, whichever separator was used.
    base = re.split(r"[\\/]", str(filename or ""))[-1]
    base = base.rsplit(".", 1)[0]
    # Keep only characters that are meaningful in a human-readable label.
    cleaned = re.sub(r"[^A-Za-z0-9 ._-]", "", base).strip(" .-_")
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned[:80] or "Uploaded dataset"


@dataclass
class QualityBreakdown:
    missing_values: float
    duplicate_records: float
    invalid_dates: float
    invalid_numeric: float

    def as_dict(self) -> dict[str, float]:
        return {
            "missing_values": round(self.missing_values, 2),
            "duplicate_records": round(self.duplicate_records, 2),
            "invalid_dates": round(self.invalid_dates, 2),
            "invalid_numeric": round(self.invalid_numeric, 2),
        }


@dataclass
class IngestionReport:
    rows_in: int = 0
    rows_out: int = 0
    columns_in: list[str] = field(default_factory=list)
    mapping: dict[str, str] = field(default_factory=dict)
    unmapped_columns: list[str] = field(default_factory=list)
    derived_columns: list[str] = field(default_factory=list)
    transformations: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    dtypes: dict[str, str] = field(default_factory=dict)
    missing_by_column: dict[str, int] = field(default_factory=dict)
    duplicates_removed: int = 0
    invalid_dates_dropped: int = 0
    invalid_numeric_fixed: int = 0
    quality_score: float = 0.0
    quality_breakdown: dict[str, float] = field(default_factory=dict)
    preview: list[dict[str, Any]] = field(default_factory=list)

    def add(self, stage: str, detail: str, affected: int = 0) -> None:
        self.transformations.append({"stage": stage, "detail": detail, "rows_affected": int(affected)})

    def as_dict(self) -> dict[str, Any]:
        return {
            "rows_in": self.rows_in,
            "rows_out": self.rows_out,
            "columns_in": self.columns_in,
            "mapping": self.mapping,
            "unmapped_columns": self.unmapped_columns,
            "derived_columns": self.derived_columns,
            "transformations": self.transformations,
            "warnings": self.warnings,
            "dtypes": self.dtypes,
            "missing_by_column": self.missing_by_column,
            "duplicates_removed": self.duplicates_removed,
            "invalid_dates_dropped": self.invalid_dates_dropped,
            "invalid_numeric_fixed": self.invalid_numeric_fixed,
            "quality_score": self.quality_score,
            "quality_breakdown": self.quality_breakdown,
            "preview": self.preview,
        }


def map_columns(columns: list[str]) -> tuple[dict[str, str], list[str]]:
    """Map source columns -> canonical names. Returns (mapping, unmapped)."""
    normalised = {c: _norm(c) for c in columns}
    mapping: dict[str, str] = {}
    taken: set[str] = set()

    # Pass 1: exact canonical / alias match.
    for canonical, aliases in SCHEMA_ALIASES.items():
        for src, n in normalised.items():
            if src in mapping or canonical in taken:
                continue
            if n == _norm(canonical) or n in aliases:
                mapping[src] = canonical
                taken.add(canonical)
                break

    # Pass 2: fuzzy containment for anything still unmapped.
    for canonical, aliases in SCHEMA_ALIASES.items():
        if canonical in taken:
            continue
        for src, n in normalised.items():
            if src in mapping or not n:
                continue
            if any(a in n or n in a for a in aliases if len(a) > 4):
                mapping[src] = canonical
                taken.add(canonical)
                break

    unmapped = [c for c in columns if c not in mapping]
    return mapping, unmapped


def _to_numeric(series: pd.Series) -> tuple[pd.Series, int]:
    """Coerce currency/percent strings to float. Returns (series, n_invalid)."""
    if pd.api.types.is_numeric_dtype(series):
        return series.astype(float), int(series.isna().sum())
    cleaned = (
        series.astype(str)
        .str.replace(r"[^\d.\-()eE]", "", regex=True)
        .str.replace(r"^\((.*)\)$", r"-\1", regex=True)  # (123) -> -123
        .replace({"": None, "-": None, ".": None})
    )
    out = pd.to_numeric(cleaned, errors="coerce")
    invalid = int(out.isna().sum() - series.isna().sum())
    return out, max(0, invalid)


def load_dataframe(content: bytes, filename: str = "upload.csv") -> pd.DataFrame:
    """Read raw CSV bytes into a DataFrame with encoding/delimiter fallbacks."""
    if not content.strip():
        raise IngestionError("The uploaded file is empty.")
    last_err: Exception | None = None
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            df = pd.read_csv(
                io.BytesIO(content),
                encoding=encoding,
                sep=None,
                engine="python",
                on_bad_lines="skip",
                skipinitialspace=True,
            )
            if df.shape[1] >= 1 and len(df) > 0:
                return df
            last_err = IngestionError("No data rows were found in the file.")
        except Exception as exc:
            last_err = exc
    raise IngestionError(f"Could not parse '{filename}' as CSV. Check the delimiter and encoding.") from last_err


def process(df_raw: pd.DataFrame) -> tuple[pd.DataFrame, IngestionReport]:
    """Run the full preprocessing pipeline. Returns (clean_df, report)."""
    report = IngestionReport()
    report.rows_in = len(df_raw)
    report.columns_in = [str(c) for c in df_raw.columns]

    if df_raw.empty:
        raise IngestionError("The dataset contains no rows.")

    # -- Stage 1: column mapping ---------------------------------------
    mapping, unmapped = map_columns(report.columns_in)
    report.mapping = mapping
    report.unmapped_columns = unmapped
    report.add("map_columns", f"Mapped {len(mapping)} source columns to the canonical schema.", len(mapping))

    df = df_raw.rename(columns=mapping)
    df = df.loc[:, ~df.columns.duplicated(keep="first")]
    canonical_cols = [c for c in df.columns if c in SCHEMA_ALIASES]
    df = df[canonical_cols].copy()

    missing_required = [c for c in REQUIRED if c not in df.columns]
    if missing_required:
        raise IngestionError(
            "Missing required column: a date column (e.g. 'order_date', 'date', "
            "'invoice_date') is needed to build a time series."
        )
    if not any(c in df.columns for c in MONETARY):
        raise IngestionError(
            "Missing revenue information. Provide a 'revenue'/'sales'/'amount' "
            "column, or 'unit_price' together with 'quantity'."
        )

    # -- Stage 2: dates -------------------------------------------------
    before = len(df)
    parsed = pd.to_datetime(df["order_date"], errors="coerce", format="mixed", dayfirst=False)
    if parsed.isna().mean() > 0.5:
        parsed = pd.to_datetime(df["order_date"], errors="coerce", dayfirst=True)
    invalid_dates = int(parsed.isna().sum())
    df["order_date"] = parsed
    df = df[df["order_date"].notna()].copy()
    report.invalid_dates_dropped = invalid_dates
    if invalid_dates:
        report.add("parse_dates", f"Dropped {invalid_dates} rows with unparseable dates.", invalid_dates)
        report.warnings.append(f"{invalid_dates} rows had invalid dates and were removed.")
    else:
        report.add("parse_dates", "All order dates parsed successfully.", before)
    if df.empty:
        raise IngestionError("No rows remained after date parsing. Check the date format.")

    # -- Stage 3: numeric coercion --------------------------------------
    invalid_numeric_total = 0
    for col in ("quantity", "unit_price", "revenue", "cost", "profit", "discount"):
        if col in df.columns:
            df[col], invalid = _to_numeric(df[col])
            invalid_numeric_total += invalid
    report.invalid_numeric_fixed = invalid_numeric_total
    if invalid_numeric_total:
        report.add(
            "coerce_numeric",
            f"Repaired {invalid_numeric_total} non-numeric values (currency symbols, separators).",
            invalid_numeric_total,
        )
    else:
        report.add("coerce_numeric", "All numeric fields were already valid.", 0)

    # -- Stage 4: missing values ----------------------------------------
    report.missing_by_column = {c: int(df[c].isna().sum()) for c in df.columns if int(df[c].isna().sum()) > 0}
    if "quantity" in df.columns:
        n = int(df["quantity"].isna().sum())
        if n:
            df["quantity"] = df["quantity"].fillna(1)
            report.add("impute", f"Filled {n} missing quantity values with 1 (single-unit assumption).", n)
    for col in ("customer_segment", "region", "country", "category", "channel", "product_name"):
        if col in df.columns:
            n = int(df[col].isna().sum())
            df[col] = df[col].astype("string").str.strip().replace({"": pd.NA})
            n = int(df[col].isna().sum())
            if n:
                df[col] = df[col].fillna("Unknown")
                report.add("impute", f"Labelled {n} missing '{col}' values as 'Unknown'.", n)

    # -- Stage 5: derive revenue / cost / profit ------------------------
    derived: list[str] = []
    if "revenue" not in df.columns:
        if "unit_price" in df.columns and "quantity" in df.columns:
            df["revenue"] = df["unit_price"] * df["quantity"]
            derived.append("revenue = unit_price x quantity")
        elif "unit_price" in df.columns:
            df["revenue"] = df["unit_price"]
            derived.append("revenue = unit_price")
    else:
        n = int(df["revenue"].isna().sum())
        if n and "unit_price" in df.columns and "quantity" in df.columns:
            fill = df["unit_price"] * df["quantity"]
            df["revenue"] = df["revenue"].fillna(fill)
            report.add("impute", f"Recomputed {n} missing revenue values from price x quantity.", n)

    _before_rev = len(df)
    df = df[df["revenue"].notna()].copy()
    _dropped_rev = _before_rev - len(df)
    if _dropped_rev:
        report.add("validate", f"Removed {_dropped_rev} rows with no usable revenue value.", _dropped_rev)
        report.warnings.append(f"{_dropped_rev} rows had no revenue value and were removed.")
    if df.empty:
        raise IngestionError("No rows contained usable revenue values.")

    if "quantity" not in df.columns:
        df["quantity"] = 1
        derived.append("quantity = 1 (not supplied)")
    if "unit_price" not in df.columns:
        df["unit_price"] = df["revenue"] / df["quantity"].replace(0, np.nan)
        df["unit_price"] = df["unit_price"].fillna(df["revenue"])
        derived.append("unit_price = revenue / quantity")

    if "profit" not in df.columns and "cost" in df.columns:
        df["profit"] = df["revenue"] - df["cost"]
        derived.append("profit = revenue - cost")
    if "cost" not in df.columns and "profit" in df.columns:
        df["cost"] = df["revenue"] - df["profit"]
        derived.append("cost = revenue - profit")
    if "profit" not in df.columns and "cost" not in df.columns:
        report.warnings.append("No cost or profit column found - margin analytics are unavailable for this dataset.")

    synthesised_ids: set[str] = set()
    for col, default in (
        ("customer_id", None),
        ("product_name", "Unspecified product"),
        ("category", "Uncategorised"),
        ("region", "Unknown"),
        ("country", "Unknown"),
        ("channel", "Unknown"),
        ("customer_segment", "Unclassified"),
        ("product_id", None),
        ("order_id", None),
    ):
        if col not in df.columns:
            if col == "customer_id":
                df[col] = "CUST-" + (df.index.astype(int) % 997).astype(str)
                derived.append("customer_id synthesised (not supplied)")
                synthesised_ids.add("customer_id")
            elif col == "order_id":
                # Assigned after de-duplication so a synthetic per-row id cannot
                # mask genuine duplicate records.
                synthesised_ids.add("order_id")
            elif col == "product_id":
                df[col] = df["product_name"].astype(str).str.slice(0, 24)
            else:
                df[col] = default
                derived.append(f"{col} = '{default}' (not supplied)")

    report.derived_columns = derived
    if derived:
        report.add("derive", "; ".join(derived), len(df))

    # -- Stage 6: duplicates & invalid rows ------------------------------
    before = len(df)
    # Never dedupe on a synthetic order_id: it is unique per row by construction
    # and would hide real duplicates. Fall back to the business-key columns.
    dup_keys = [
        c
        for c in ("order_id", "customer_id", "product_id", "order_date", "revenue", "quantity")
        if c in df.columns and c not in synthesised_ids
    ] or ["order_date", "revenue"]
    df = df.drop_duplicates(subset=dup_keys, keep="first")
    dupes = before - len(df)
    report.duplicates_removed = dupes
    if dupes:
        report.add("deduplicate", f"Removed {dupes} duplicate rows (matched on {', '.join(dup_keys)}).", dupes)

    before = len(df)
    df = df[df["revenue"] > 0]
    dropped_neg = before - len(df)
    if dropped_neg:
        report.add(
            "validate", f"Removed {dropped_neg} rows with zero or negative revenue (returns/credits).", dropped_neg
        )
        report.warnings.append(f"{dropped_neg} non-positive revenue rows were excluded from analytics.")
    if df.empty:
        raise IngestionError("No rows with positive revenue remained after cleaning.")

    # -- Stage 7: feature extraction -------------------------------------
    if "order_id" in synthesised_ids:
        df = df.reset_index(drop=True)
        df["order_id"] = "ORD-" + (df.index + 1).astype(str).str.zfill(6)
        derived.append("order_id synthesised (sequential, post-deduplication)")
        report.derived_columns = derived
    df["quantity"] = df["quantity"].clip(lower=1)
    df["year"] = df["order_date"].dt.year
    df["month"] = df["order_date"].dt.to_period("M").astype(str)
    df["week"] = df["order_date"].dt.to_period("W").apply(lambda p: p.start_time.date().isoformat())
    df["day_of_week"] = df["order_date"].dt.day_name()
    df["is_weekend"] = df["order_date"].dt.weekday >= 5
    if "profit" in df.columns:
        df["margin_pct"] = np.where(df["revenue"] > 0, df["profit"] / df["revenue"] * 100, np.nan)
    report.add(
        "feature_engineering",
        "Derived calendar features (year, month, week, day of week, weekend flag) and margin %.",
        len(df),
    )

    df = df.sort_values("order_date").reset_index(drop=True)
    for col in (
        "order_id",
        "customer_id",
        "product_id",
        "product_name",
        "category",
        "region",
        "country",
        "channel",
        "customer_segment",
    ):
        if col in df.columns:
            df[col] = df[col].astype(str)

    # -- Stage 8: profiling ----------------------------------------------
    report.rows_out = len(df)
    report.dtypes = {c: str(df[c].dtype) for c in df.columns}
    report.quality_score, breakdown = quality_score(report, df)
    report.quality_breakdown = breakdown.as_dict()
    preview = df.head(MAX_PREVIEW_ROWS).copy()
    preview["order_date"] = preview["order_date"].dt.strftime("%Y-%m-%d")
    report.preview = preview.replace({np.nan: None}).to_dict(orient="records")

    log.info(
        "ingestion complete",
        extra={
            "extra_fields": {"rows_in": report.rows_in, "rows_out": report.rows_out, "quality": report.quality_score}
        },
    )
    return df, report


def quality_score(report: IngestionReport, df: pd.DataFrame) -> tuple[float, QualityBreakdown]:
    """Composite 0-100 data quality score from four measurable penalties."""
    total_in = max(1, report.rows_in)
    cells = max(1, len(df) * max(1, len(df.columns)))

    missing_pen = min(100.0, float(df.isna().sum().sum()) / cells * 100)
    dup_pen = min(100.0, report.duplicates_removed / total_in * 100)
    date_pen = min(100.0, report.invalid_dates_dropped / total_in * 100)
    num_pen = min(100.0, report.invalid_numeric_fixed / total_in * 100)

    breakdown = QualityBreakdown(
        missing_values=100 - missing_pen,
        duplicate_records=100 - dup_pen,
        invalid_dates=100 - date_pen,
        invalid_numeric=100 - num_pen,
    )
    score = (
        breakdown.missing_values * 0.35
        + breakdown.duplicate_records * 0.25
        + breakdown.invalid_dates * 0.25
        + breakdown.invalid_numeric * 0.15
    )
    return round(max(0.0, min(100.0, score)), 1), breakdown


def dataset_fingerprint(df: pd.DataFrame) -> str:
    """Stable short hash used as the data version in MLOps metadata."""
    h = hashlib.sha256()
    h.update(str(df.shape).encode())
    h.update(",".join(map(str, df.columns)).encode())
    h.update(str(df["order_date"].min()).encode())
    h.update(str(df["order_date"].max()).encode())
    h.update(f"{df['revenue'].sum():.2f}".encode())
    return h.hexdigest()[:12]
