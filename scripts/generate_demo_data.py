"""Generate a realistic demo sales dataset for SalesPulse AI.

The dataset is deterministic (fixed seed) so analytics, models and tests are
reproducible. It encodes a believable business narrative rather than noise:

  * ~24 months of daily orders with an underlying growth trend
  * weekly seasonality (weekday-heavy B2B ordering, quiet weekends)
  * yearly seasonality (Q4 retail peak, February trough)
  * segment behaviour: Enterprise = fewer, larger orders; Consumer = many small
  * regional stories: North America compounding, West/EMEA softening late
  * product life cycles: rising stars, steady cash cows, declining laggards
  * deliberate, explainable anomalies the anomaly detector should surface

Usage:  python scripts/generate_demo_data.py
"""

from __future__ import annotations

import csv
import hashlib
import math
import random
from datetime import date, timedelta
from pathlib import Path

SEED = 20240517
OUT = Path(__file__).resolve().parents[1] / "data" / "demo" / "sales_demo.csv"

START = date(2024, 1, 1)
END = date(2025, 12, 31)

REGIONS = {
    # region: (countries, base weight, late-period momentum)
    "North America": (["United States", "Canada"], 0.34, 1.28),
    "Europe": (["Germany", "United Kingdom", "France", "Netherlands"], 0.26, 1.02),
    "Asia Pacific": (["India", "Japan", "Singapore", "Australia"], 0.22, 1.18),
    "West": (["United States"], 0.11, 0.74),  # declining story
    "Latin America": (["Brazil", "Mexico"], 0.07, 0.95),
}

SEGMENTS = {
    # segment: (weight, order-size multiplier, qty lambda, discount)
    "Enterprise": (0.22, 3.05, 6.0, 0.07),
    "SMB": (0.38, 1.25, 3.0, 0.04),
    "Consumer": (0.40, 0.62, 1.8, 0.02),
}

CHANNELS = {"Direct Sales": 0.34, "Online": 0.38, "Partner": 0.18, "Reseller": 0.10}

# product: (category, unit price, cost ratio, base weight, lifecycle)
PRODUCTS = {
    "Atlas Analytics Suite": ("Software", 480.0, 0.22, 0.13, "star"),
    "Orbit CRM Pro": ("Software", 320.0, 0.25, 0.11, "cash_cow"),
    "Pulse Data Connector": ("Software", 145.0, 0.30, 0.09, "star"),
    "Beacon Support Plan": ("Services", 210.0, 0.48, 0.10, "steady"),
    "Onboarding Accelerator": ("Services", 650.0, 0.52, 0.06, "growth"),
    "Sentinel Security Add-on": ("Software", 265.0, 0.28, 0.08, "growth"),
    "Nimbus Cloud Storage": ("Infrastructure", 95.0, 0.42, 0.12, "cash_cow"),
    "Vertex Edge Gateway": ("Hardware", 1250.0, 0.63, 0.05, "steady"),
    "Halo Wireless Sensor": ("Hardware", 180.0, 0.58, 0.08, "declining"),
    "Relay Field Terminal": ("Hardware", 740.0, 0.61, 0.05, "declining"),
    "Compass Training Pack": ("Services", 390.0, 0.45, 0.06, "steady"),
    "Ember Reporting Module": ("Software", 175.0, 0.27, 0.07, "growth"),
}

LIFECYCLE = {
    "star": (0.62, 1.85),
    "growth": (0.78, 1.42),
    "cash_cow": (1.02, 1.03),
    "steady": (1.00, 0.98),
    "declining": (1.22, 0.74),
}


def product_sku(product: str) -> str:
    """Stable SKU for a product name.

    Python's built-in hash() is randomised per process (PYTHONHASHSEED), so
    using it here made the "deterministic" dataset differ on every run. A
    content hash keeps SKUs stable across runs and machines.
    """
    digest = hashlib.sha256(product.encode("utf-8")).hexdigest()
    return f"SKU-{int(digest[:8], 16) % 9000 + 1000}"


def weighted_choice(rng: random.Random, mapping: dict[str, float]) -> str:
    keys = list(mapping)
    return rng.choices(keys, weights=[mapping[k] for k in keys], k=1)[0]


def build_customers(rng: random.Random) -> list[dict]:
    customers = []
    counts = {"Enterprise": 340, "SMB": 1750, "Consumer": 6200}
    cid = 1000
    for seg, n in counts.items():
        for _ in range(n):
            cid += 1
            region = weighted_choice(rng, {r: v[1] for r, v in REGIONS.items()})
            country = rng.choice(REGIONS[region][0])
            # Cohort: when the customer first appears (drives new/returning mix)
            span = (END - START).days
            # Acquisition accelerates over time (growing business): sample a
            # cohort day skewed towards the start but with steady new arrivals.
            cohort_day = int(min(span, rng.betavariate(1.25, 2.0) * span))
            customers.append(
                {
                    "customer_id": f"CUST-{cid}",
                    "customer_segment": seg,
                    "region": region,
                    "country": country,
                    "cohort_day": cohort_day,
                    "loyalty": rng.betavariate(
                        *{"Enterprise": (2.6, 1.6), "SMB": (1.9, 2.4), "Consumer": (1.15, 3.4)}[seg]
                    ),
                }
            )
    return customers


def seasonality(d: date) -> float:
    """Combined weekly + yearly seasonal multiplier."""
    doy = d.timetuple().tm_yday
    yearly = 1.0 + 0.14 * math.sin(2 * math.pi * (doy - 260) / 365.0)
    if d.month == 12:
        yearly *= 1.24 if d.day <= 22 else 0.82  # Q4 peak then holiday lull
    if d.month == 11 and d.day >= 24:
        yearly *= 1.30  # Black Friday window
    if d.month == 2:
        yearly *= 0.90  # winter trough
    weekday = d.weekday()
    weekly = [1.14, 1.16, 1.12, 1.08, 0.98, 0.55, 0.48][weekday]
    return yearly * weekly


def trend(d: date) -> float:
    """Underlying compounding growth, ~78% annualised, with a mid-2025 plateau."""
    t = (d - START).days / 365.0
    base = 1.0 * (1.78**t)
    if d >= date(2025, 7, 1):
        base *= 0.975  # mild plateau the forecast/insights should notice
    return base


def region_momentum(region: str, d: date) -> float:
    late = max(0.0, (d - START).days / (END - START).days - 0.45) / 0.55
    return 1.0 + (REGIONS[region][2] - 1.0) * late


def product_momentum(product: str, d: date) -> float:
    start_mult, end_mult = LIFECYCLE[PRODUCTS[product][4]]
    p = (d - START).days / (END - START).days
    return start_mult + (end_mult - start_mult) * p


# Deliberate anomalies: (start, end, product|None, region|None, multiplier, note)
ANOMALIES = [
    (date(2025, 9, 8), date(2025, 9, 14), "Pulse Data Connector", None, 2.45, "viral integration launch"),
    (date(2025, 4, 14), date(2025, 4, 20), None, "Asia Pacific", 1.85, "regional campaign"),
    (date(2025, 6, 9), date(2025, 6, 12), None, "West", 0.32, "channel outage"),
    (date(2024, 11, 25), date(2024, 11, 30), None, None, 1.55, "Black Friday surge"),
]


def anomaly_multiplier(d: date, product: str, region: str) -> float:
    m = 1.0
    for start, end, prod, reg, mult, _ in ANOMALIES:
        if start <= d <= end and (prod is None or prod == product) and (reg is None or reg == region):
            m *= mult
    return m


def main() -> None:
    rng = random.Random(SEED)
    customers = build_customers(rng)
    OUT.parent.mkdir(parents=True, exist_ok=True)

    rows: list[dict] = []
    order_no = 500000
    day = START
    while day <= END:
        base_orders = 118 * seasonality(day) * trend(day)
        n_orders = max(0, int(rng.gauss(base_orders, base_orders * 0.11)))
        day_index = (day - START).days

        for _ in range(n_orders):
            # Pick a customer that already exists at this date
            for _attempt in range(6):
                cust = rng.choice(customers)
                if cust["cohort_day"] <= day_index:
                    break
            else:
                continue
            if rng.random() > 0.35 + 0.65 * cust["loyalty"]:
                continue

            region = cust["region"]
            seg = cust["customer_segment"]
            _seg_w, _size_mult, qty_lambda, disc = SEGMENTS[seg]

            weights = {p: PRODUCTS[p][3] * product_momentum(p, day) for p in PRODUCTS}
            if seg == "Consumer":
                for p in weights:
                    if PRODUCTS[p][0] == "Hardware":
                        weights[p] *= 1.35
                    if PRODUCTS[p][0] == "Services":
                        weights[p] *= 0.45
            if seg == "Enterprise":
                for p in weights:
                    if PRODUCTS[p][0] in ("Services", "Software"):
                        weights[p] *= 1.40
            product = weighted_choice(rng, weights)
            category, price, cost_ratio, _bw, _lc = PRODUCTS[product]

            mult = region_momentum(region, day) * anomaly_multiplier(day, product, region)
            if rng.random() > min(0.97, 0.52 * mult) and mult < 1.0 and rng.random() < 0.6:
                continue

            qty = max(1, int(rng.expovariate(1.0 / max(1.0, qty_lambda * (0.6 + 0.5 * mult)))))
            qty = min(qty, 45)

            unit_price = round(price * rng.uniform(0.94, 1.09) * (1 - disc), 2)
            revenue = round(unit_price * qty, 2)
            cost = round(unit_price * cost_ratio * rng.uniform(0.95, 1.06) * qty, 2)

            order_no += 1
            rows.append(
                {
                    "order_id": f"ORD-{order_no}",
                    "order_date": day.isoformat(),
                    "customer_id": cust["customer_id"],
                    "customer_segment": seg,
                    "product_id": product_sku(product),
                    "product_name": product,
                    "category": category,
                    "region": region,
                    "country": cust["country"],
                    "channel": weighted_choice(rng, CHANNELS),
                    "quantity": qty,
                    "unit_price": f"{unit_price:.2f}",
                    "revenue": f"{revenue:.2f}",
                    "cost": f"{cost:.2f}",
                    "profit": f"{revenue - cost:.2f}",
                }
            )
        day += timedelta(days=1)

    fields = list(rows[0].keys())
    with OUT.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

    total_rev = sum(float(r["revenue"]) for r in rows)
    print(f"wrote {len(rows):,} rows -> {OUT}")
    print(f"revenue total: ${total_rev:,.0f}")
    print(f"date range: {rows[0]['order_date']} .. {rows[-1]['order_date']}")


if __name__ == "__main__":
    main()
