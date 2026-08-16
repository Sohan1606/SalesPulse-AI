"""Falcon Analyst - the grounded reasoning layer.

Pipeline (mirrors the architecture documented in the README):

    question -> intent detection -> entity resolution -> analytics query
             -> evidence assembly -> reasoning -> answer + evidence + action

Design notes
------------
The default provider is `deterministic`: a real analytical reasoner that
resolves the question against the computed :class:`AnalyticsContext` and
composes an answer from actual figures. It is *not* keyword-to-canned-string
matching - intent classification selects a **query plan**, the plan is executed
against the data, and the wording is generated from whatever the numbers turn
out to be. If the data does not support an answer, it says so.

An LLM can be plugged in without touching callers by implementing
:class:`LLMProvider`: the same context object is serialised into the prompt, so
the model is constrained to the same grounded evidence.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Protocol

from ..core.config import settings
from .context import AnalyticsContext
from .insights import Insight, _money, _pct, generate_insights


class LLMProvider(Protocol):
    """Interface an external LLM must satisfy to replace the deterministic engine."""

    def complete(self, system: str, user: str, context: dict[str, Any]) -> str: ...


@dataclass
class Answer:
    answer: str
    evidence: list[dict[str, Any]]
    action: str | None
    intent: str
    confidence: str
    engine: str
    followups: list[str]
    references: list[str]

    def as_dict(self) -> dict[str, Any]:
        return {
            "answer": self.answer,
            "evidence": self.evidence,
            "action": self.action,
            "intent": self.intent,
            "confidence": self.confidence,
            "engine": self.engine,
            "followups": self.followups,
            "references": self.references,
        }


# ----------------------------------------------------------------- intents
# Patterns are matched in order; the first hit wins. Stems are used instead of
# whole words (`customer` also matches `customers`, `products`, etc.) because
# `\bcustomer\b` silently fails on the plural - a real bug caught by tests.
INTENT_PATTERNS: list[tuple[str, list[str]]] = [
    (
        "revenue_change",
        [
            r"\bwhy\b.*\brevenue\b",
            r"revenue.*(chang|up|down|decreas|increas|drop|grow|fall)",
            r"what.*(happened|changed).*(revenue|sales)",
            r"\bsales\b.*(up|down|chang)",
        ],
    ),
    (
        "best_performer",
        [
            r"\b(best|top|strongest|highest|leading)\b",
            r"who.*(performing|winning)",
            r"which.*(region|product|segment|channel|category).*(best|top|most)",
        ],
    ),
    (
        "worst_performer",
        [
            r"\b(worst|weakest|lowest|underperform|struggling|declin)",
            r"which.*(region|product|segment).*(bad|poor|worst)",
        ],
    ),
    (
        "anomaly",
        [r"\b(anomal|unusual|strange|spike|outlier|irregular|odd|weird)", r"unusual behaviour|unusual behavior"],
    ),
    ("forecast", [r"\b(forecast|predict|projection|future|outlook)", r"next (month|week|quarter|\d+ ?days?)"]),
    ("funnel", [r"\b(funnel|pipeline|conversion|drop.?off|bottleneck)"]),
    ("margin", [r"\b(margin|profit|cogs|profitab)"]),
    ("customer", [r"\b(customer|client|account|retention|churn|repeat buyer|loyal|buyer)"]),
    ("product", [r"\b(product|sku|item|catalog)"]),
    ("comparison", [r"\bcompare\b|\bversus\b|\bvs\b"]),
    (
        "opportunity",
        [r"\b(opportunit|potential|upside|invest|priorit|focus)", r"where should|biggest (win|opportunit)"],
    ),
    ("action", [r"what should i do|next step|recommend|advice|\baction\b|what now|where.*focus next"]),
    ("region", [r"\b(region|countr|geograph|market|territor)"]),
    ("summary", [r"\b(summar|overview|how are we|how is the business|status|performance)"]),
]

DIMENSION_HINTS = {
    "region": [
        "region",
        "country",
        "geography",
        "market",
        "territory",
        "north america",
        "europe",
        "asia",
        "west",
        "latin",
    ],
    "product": ["product", "sku", "item"],
    "category": ["category", "categories"],
    "segment": ["segment", "enterprise", "smb", "consumer", "tier"],
    "channel": ["channel", "online", "partner", "direct", "reseller"],
}


def detect_intent(question: str) -> str:
    q = question.lower().strip()
    for intent, patterns in INTENT_PATTERNS:
        if any(re.search(p, q) for p in patterns):
            return intent
    return "summary"


def detect_dimension(question: str, default: str = "region") -> str:
    q = question.lower()
    best, best_pos = default, len(q) + 1
    for dim, hints in DIMENSION_HINTS.items():
        for h in hints:
            pos = q.find(h)
            if pos != -1 and pos < best_pos:
                best, best_pos = dim, pos
    return best


def _ev(label: str, value: Any) -> dict[str, Any]:
    return {"label": label, "value": value}


# -------------------------------------------------------------- reasoning
def _answer_revenue_change(ctx: AnalyticsContext) -> Answer:
    change = ctx.deltas.get("revenue")
    if change is None:
        return Answer(
            "There is no comparable previous period in this dataset, so I cannot measure a revenue change yet.",
            [_ev("Current revenue", _money(ctx.totals["revenue"]))],
            None,
            "revenue_change",
            "low",
            "deterministic",
            ["What is my best performing region?", "Show me unusual behaviour."],
            [],
        )
    direction = "up" if change > 0 else "down"
    region_drivers = ctx.drivers.get("region", [])[:3]
    seg_drivers = ctx.drivers.get("segment", [])[:2]
    prod_drivers = ctx.drivers.get("product", [])[:2]

    lines = [
        f"**Revenue is {direction} {abs(change):.1f}%** — {_money(ctx.totals['revenue'])} this period "
        f"({ctx.period['start']} to {ctx.period['end']}) versus {_money(ctx.previous_totals['revenue'])} in the "
        f"previous {ctx.dataset['window_days']} days, a swing of {_money(ctx.deltas.get('revenue_abs', 0))}.",
    ]
    if region_drivers:
        lines.append("\n**Main drivers**")
        for d in region_drivers:
            share = (
                f", {d['share_of_change_pct']}% of the total change" if d.get("share_of_change_pct") is not None else ""
            )
            lines.append(f"• {d['name']} {_pct(d['growth_pct'])} ({_money(d['delta'])}{share})")
    if seg_drivers:
        lines.append(
            f"• Segment: {seg_drivers[0]['name']} {_pct(seg_drivers[0]['growth_pct'])} ({_money(seg_drivers[0]['delta'])})"
        )
    if prod_drivers:
        lines.append(
            f"• Product: {prod_drivers[0]['name']} {_pct(prod_drivers[0]['growth_pct'])} ({_money(prod_drivers[0]['delta'])})"
        )

    orders_delta, aov_delta = ctx.deltas.get("orders"), ctx.deltas.get("aov")
    if orders_delta is not None and aov_delta is not None:
        if abs(orders_delta) > abs(aov_delta):
            lines.append(
                f"\nThe move is **volume-led**: orders {_pct(orders_delta)} while average order value only moved {_pct(aov_delta)}."
            )
        else:
            lines.append(
                f"\nThe move is **price/mix-led**: average order value {_pct(aov_delta)} while order count moved {_pct(orders_delta)}."
            )

    top = region_drivers[0]["name"] if region_drivers else "the leading region"
    action = (
        f"Double down on {top}: confirm inventory and campaign coverage there, and document what drove the lift so it can be replicated."
        if change > 0
        else f"Run a root-cause review on {top} this week — check pipeline coverage, pricing and fulfilment before the next cycle."
    )
    evidence = [
        _ev("Current period", f"{_money(ctx.totals['revenue'])} ({ctx.period['start']} → {ctx.period['end']})"),
        _ev("Previous period", _money(ctx.previous_totals["revenue"])),
        _ev("Change", f"{_pct(change)} ({_money(ctx.deltas.get('revenue_abs', 0))})"),
        _ev("Orders", f"{ctx.totals['orders']:,} ({_pct(orders_delta)})"),
        _ev("Average order value", f"{_money(ctx.totals['aov'])} ({_pct(aov_delta)})"),
    ]
    return Answer(
        "\n".join(lines),
        evidence,
        action,
        "revenue_change",
        "high",
        "deterministic",
        ["Which region is driving this?", "What is the 30-day forecast?", "Show me unusual behaviour."],
        ["analytics/overview", "analytics/sales"],
    )


def _answer_performer(ctx: AnalyticsContext, question: str, best: bool, intent: str | None = None) -> Answer:
    """Rank a dimension by revenue.

    `intent` lets the caller preserve the intent detected upstream (e.g. a bare
    "regions" query routes here but is genuinely a `region` intent). Reporting a
    hardcoded label would make the API's `intent` field disagree with
    detect_intent().
    """
    dim = detect_dimension(question, "region")
    resolved_intent = intent or ("best_performer" if best else "worst_performer")
    rows = [r for r in ctx.dimensions.get(dim, []) if r.get("revenue")]
    if not rows:
        return Answer(
            f"I do not have {dim} information in this dataset.",
            [],
            None,
            resolved_intent,
            "low",
            "deterministic",
            ["How is revenue trending?"],
            [],
        )

    ranked = sorted(rows, key=lambda r: r["revenue"], reverse=True)
    pick = ranked[0] if best else ranked[-1]
    growth_ranked = [r for r in rows if r.get("growth_pct") is not None]
    fastest = max(growth_ranked, key=lambda r: r["growth_pct"]) if growth_ranked else None
    slowest = min(growth_ranked, key=lambda r: r["growth_pct"]) if growth_ranked else None

    label = dim if dim != "product" else "product"
    if best:
        lines = [
            f"**{pick['name']} is your strongest {label}** with {_money(pick['revenue'])} — "
            f"{pick['share_pct']:.1f}% of revenue in this period across {pick['orders']:,} orders."
        ]
        if pick.get("growth_pct") is not None:
            lines.append(f"It grew {_pct(pick['growth_pct'])} versus the previous period.")
        if fastest and fastest["name"] != pick["name"]:
            lines.append(
                f"\nBy *growth* rather than size, {fastest['name']} leads at {_pct(fastest['growth_pct'])} "
                f"(on {_money(fastest['revenue'])}), which makes it the better scaling candidate."
            )
        action = (
            f"Keep {pick['name']} well supplied and use {fastest['name']} as the growth bet for next cycle."
            if fastest and fastest["name"] != pick["name"]
            else f"Protect {pick['name']} — it carries {pick['share_pct']:.1f}% of revenue."
        )
    else:
        lines = [
            f"**{pick['name']} is the weakest {label} by revenue** at {_money(pick['revenue'])} "
            f"({pick['share_pct']:.1f}% of the total, {pick['orders']:,} orders)."
        ]
        if slowest and slowest.get("growth_pct") is not None and slowest["growth_pct"] < 0:
            lines.append(
                f"\nThe sharpest *decline* is {slowest['name']} at {_pct(slowest['growth_pct'])} — "
                f"that matters more than absolute size because it is losing ground."
            )
        action = (
            f"Review {slowest['name']} first: it is declining {_pct(slowest['growth_pct'])} and still carries "
            f"{slowest['share_pct']:.1f}% of revenue."
            if slowest and slowest.get("growth_pct") is not None and slowest["growth_pct"] < 0
            else f"Decide whether {pick['name']} deserves investment or should be de-prioritised."
        )

    lines.append("\n**Full ranking**")
    for r in ranked[:5]:
        lines.append(f"• {r['name']}: {_money(r['revenue'])} ({r['share_pct']:.1f}%, {_pct(r.get('growth_pct'))})")

    evidence = [
        _ev(f"{r['name']}", f"{_money(r['revenue'])} · {r['share_pct']:.1f}% · {_pct(r.get('growth_pct'))}")
        for r in ranked[:4]
    ]
    return Answer(
        "\n".join(lines),
        evidence,
        action,
        resolved_intent,
        "high",
        "deterministic",
        ["Why is revenue changing?", "What should I do next?", "Show me product performance."],
        [f"analytics/{dim}"],
    )


def _answer_anomaly(ctx: AnalyticsContext) -> Answer:
    summary = ctx.anomalies.get("summary", {})
    ents = ctx.entity_anomalies[:3]
    if not summary.get("total") and not ents:
        return Answer(
            "No statistically unusual movements were detected in this period. Revenue is tracking within its normal range "
            f"across {summary.get('periods_analysed', 0)} periods analysed.",
            [_ev("Periods analysed", summary.get("periods_analysed", 0)), _ev("Anomalies found", 0)],
            "No action needed on anomalies — keep monitoring.",
            "anomaly",
            "high",
            "deterministic",
            ["Why is revenue changing?", "What is the forecast?"],
            ["insights"],
        )
    lines = [
        f"**{summary.get('total', 0)} anomalies detected** across {summary.get('periods_analysed', 0)} "
        f"{ctx.anomalies.get('granularity', 'daily')} periods — {summary.get('spikes', 0)} spikes and "
        f"{summary.get('drops', 0)} drops, with {summary.get('high_severity', 0)} high severity."
    ]
    if ents:
        lines.append("\n**Most significant movements**")
        for e in ents:
            lines.append(
                f"• {e['entity']}: {_money(e['value'])} in the week of {e['date']} vs {_money(e['expected'] or 0)} expected "
                f"({e['deviation_pct']:+.0f}%, z={e['z_score']})"
            )
    lines.append(
        "\nDetection uses a rolling z-score plus an Isolation Forest; "
        f"{summary.get('confirmed_by_both', 0)} points were flagged by both methods, which makes those the most reliable."
    )
    first = ents[0] if ents else None
    action = (
        f"Check {first['entity']} first — {'confirm stock cover for the spike' if first['direction'] == 'spike' else 'investigate availability and pricing for the drop'}."
        if first
        else "Review the flagged dates against your campaign calendar."
    )
    evidence = [
        _ev("Total anomalies", summary.get("total", 0)),
        _ev("High severity", summary.get("high_severity", 0)),
        _ev("Confirmed by both methods", summary.get("confirmed_by_both", 0)),
    ]
    evidence += [_ev(e["entity"], f"{e['deviation_pct']:+.0f}% (z={e['z_score']})") for e in ents[:2]]
    return Answer(
        "\n".join(lines),
        evidence,
        action,
        "anomaly",
        "high",
        "deterministic",
        ["What should I do next?", "Which product is growing fastest?"],
        ["insights"],
    )


def _answer_forecast(ctx: AnalyticsContext) -> Answer:
    fc = ctx.forecast
    if not fc:
        return Answer(
            "There is not enough history in this dataset to produce a reliable forecast yet.",
            [_ev("Rows available", ctx.dataset.get("rows", 0))],
            None,
            "forecast",
            "low",
            "deterministic",
            ["How is revenue trending?"],
            ["forecast"],
        )
    change = fc.get("expected_change_pct")
    metrics = fc.get("metrics") or {}
    lines = [
        f"**{_money(fc['projected_revenue'])} projected over the next {fc['horizon_days']} days** "
        f"versus {_money(fc['last_30d_revenue'])} in the trailing 30 days ({_pct(change)})."
    ]
    lines.append(
        f"\nThe model is `{fc['model'].replace('_', ' ')}`, selected automatically by rolling-origin backtest. "
        + (
            f"Out-of-sample error is {metrics['mape']:.1f}% MAPE (RMSE {_money(metrics.get('rmse', 0))})."
            if metrics.get("mape")
            else ""
        )
    )
    lines.append(
        "This is a **baseline statistical forecast** — it extrapolates trend and weekly seasonality and knows "
        "nothing about planned campaigns, pricing changes or one-off deals."
    )
    if fc.get("drivers"):
        lines.append("\n**What the model leans on**")
        for d in fc["drivers"][:4]:
            lines.append(f"• {d['feature']}: {d['importance_pct']}% of the signal")
    action = (
        "Pull forward pipeline activity now — the projection points down and there is still time to close the gap."
        if change is not None and change < 0
        else "Confirm inventory and staffing can absorb the projected volume."
    )
    evidence = [
        _ev("Projected", _money(fc["projected_revenue"])),
        _ev("Trailing 30 days", _money(fc["last_30d_revenue"])),
        _ev("Expected change", _pct(change)),
        _ev("Model", fc["model"].replace("_", " ")),
    ]
    if metrics.get("mape"):
        evidence.append(_ev("Backtest MAPE", f"{metrics['mape']:.1f}%"))
    return Answer(
        "\n".join(lines),
        evidence,
        action,
        "forecast",
        "medium",
        "deterministic",
        ["What is driving the trend?", "Where is the biggest risk?"],
        ["forecast"],
    )


def _answer_customer(ctx: AnalyticsContext) -> Answer:
    m = ctx.customers.get("metrics", {})
    if not m:
        return Answer(
            "This dataset does not contain customer identifiers, so customer analytics are unavailable.",
            [],
            None,
            "customer",
            "low",
            "deterministic",
            ["Show me product performance."],
            [],
        )
    segs = ctx.dimensions.get("segment", [])
    lines = [
        f"**{m.get('active_customers', 0):,} active customers** this period, of which "
        f"{m.get('new_customers', 0):,} are new and {m.get('returning_customers', 0):,} returning. "
        f"Average customer value is {_money(m.get('avg_customer_value', 0))}."
    ]
    if m.get("retention_pct") is not None:
        lines.append(
            f"Retention versus the previous period is {m['retention_pct']:.1f}%, with a "
            f"{m.get('repeat_rate_pct', 0):.1f}% repeat purchase rate."
        )
    if segs:
        lines.append("\n**By segment**")
        for s in segs[:4]:
            lines.append(
                f"• {s['name']}: {_money(s['revenue'])} ({s['share_pct']:.1f}%), AOV {_money(s['aov'])}, "
                f"{s.get('customers', 0):,} customers"
            )
    champs = [o for o in ctx.customers.get("opportunities", []) if o["quadrant"] == "High value, low frequency"]
    action = (
        f"Target the {len(champs)} high-value, low-frequency accounts with a scheduled check-in — they are the "
        "cheapest incremental revenue available."
        if len(champs) >= 3
        else "Focus retention effort on the top revenue quintile before chasing new acquisition."
    )
    if champs:
        lines.append(
            f"\n{len(champs)} accounts sit in the **high value, low frequency** quadrant — proven spend, "
            "under-served cadence."
        )
    evidence = [
        _ev("Active customers", f"{m.get('active_customers', 0):,}"),
        _ev("New customers", f"{m.get('new_customers', 0):,}"),
        _ev("Repeat rate", f"{m.get('repeat_rate_pct', 0):.1f}%"),
        _ev("Avg customer value", _money(m.get("avg_customer_value", 0))),
    ]
    return Answer(
        "\n".join(lines),
        evidence,
        action,
        "customer",
        "high",
        "deterministic",
        ["Which segment is most valuable?", "What should I do next?"],
        ["analytics/customers"],
    )


def _answer_product(ctx: AnalyticsContext) -> Answer:
    matrix = ctx.products.get("matrix", [])
    top = ctx.products.get("top", [])
    if not top:
        return Answer(
            "No product information is available in this dataset.",
            [],
            None,
            "product",
            "low",
            "deterministic",
            ["How is revenue trending?"],
            [],
        )
    stars = [m for m in matrix if m["quadrant"] == "Stars"]
    growth = [m for m in matrix if m["quadrant"] == "Growth Opportunities"]
    under = ctx.products.get("underperformers", [])
    lines = [f"**{top[0]['name']} leads** with {_money(top[0]['revenue'])} ({top[0]['share_pct']:.1f}% of revenue)."]
    lines.append("\n**Top products**")
    for p in top[:4]:
        lines.append(f"• {p['name']}: {_money(p['revenue'])} ({_pct(p.get('growth_pct'))})")
    if stars:
        lines.append(f"\n**Stars** (high revenue + high growth): {', '.join(s['name'] for s in stars[:3])}")
    if growth:
        lines.append(f"**Growth opportunities** (small but accelerating): {', '.join(g['name'] for g in growth[:3])}")
    if under:
        lines.append(f"**Underperformers**: {', '.join(u['name'] for u in under[:3])}")
    action = (
        f"Prioritise {growth[0]['name']} — {_pct(growth[0]['growth_pct'])} growth on a "
        f"{growth[0]['share_pct']:.1f}% revenue base is the clearest scale signal in the catalogue."
        if growth
        else f"Protect availability for {top[0]['name']}."
    )
    evidence = [_ev(p["name"], f"{_money(p['revenue'])} · {_pct(p.get('growth_pct'))}") for p in top[:4]]
    return Answer(
        "\n".join(lines),
        evidence,
        action,
        "product",
        "high",
        "deterministic",
        ["Where is the biggest opportunity?", "Show me unusual behaviour."],
        ["analytics/products"],
    )


def _answer_margin(ctx: AnalyticsContext) -> Answer:
    if not ctx.dataset.get("has_profit"):
        return Answer(
            "This dataset has no cost or profit column, so margin cannot be calculated. Add a `cost` or `profit` "
            "column to the CSV and margin analytics will appear automatically.",
            [_ev("Columns available", "revenue, quantity, unit_price")],
            None,
            "margin",
            "high",
            "deterministic",
            ["How is revenue trending?", "Which product sells most?"],
            ["data"],
        )
    lines = [
        f"**Gross margin is {ctx.totals['margin_pct']:.1f}%** — {_money(ctx.totals['profit'])} profit on "
        f"{_money(ctx.totals['revenue'])} of revenue."
    ]
    if ctx.deltas.get("margin_pct") is not None:
        lines.append(f"That is {_pct(ctx.deltas['margin_pct'])} versus the previous period.")
    cats = [c for c in ctx.dimensions.get("category", []) if c.get("margin_pct") is not None]
    if cats:
        best = max(cats, key=lambda c: c["margin_pct"])
        worst = min(cats, key=lambda c: c["margin_pct"])
        lines.append(
            f"\n**{best['name']}** is the most profitable category at {best['margin_pct']:.1f}% margin, "
            f"**{worst['name']}** the least at {worst['margin_pct']:.1f}%."
        )
        lines.append("\n**Margin by category**")
        for c in sorted(cats, key=lambda c: c["margin_pct"], reverse=True)[:5]:
            lines.append(f"• {c['name']}: {c['margin_pct']:.1f}% on {_money(c['revenue'])}")
        action = (
            f"Shift mix toward {best['name']} where possible, and review pricing or sourcing for {worst['name']} — "
            f"the {best['margin_pct'] - worst['margin_pct']:.0f} point spread is worth closing."
        )
    else:
        action = "Track margin by category to find where mix is diluting profitability."
    evidence = [
        _ev("Gross profit", _money(ctx.totals["profit"])),
        _ev("Margin", f"{ctx.totals['margin_pct']:.1f}%"),
        _ev("Revenue", _money(ctx.totals["revenue"])),
    ]
    return Answer(
        "\n".join(lines),
        evidence,
        action,
        "margin",
        "high",
        "deterministic",
        ["Which product is most profitable?", "Why is revenue changing?"],
        ["analytics/sales"],
    )


def _answer_funnel(ctx: AnalyticsContext) -> Answer:
    f = ctx.funnel
    if not f.get("stages"):
        return Answer(
            "Not enough customer activity in this period to build a funnel.",
            [],
            None,
            "funnel",
            "low",
            "deterministic",
            ["How is revenue trending?"],
            [],
        )
    lines = ["**Customer journey this period**"]
    for s in f["stages"]:
        lines.append(f"• {s['stage']}: {s['count']:,} ({s['conversion_from_top_pct']:.0f}% of the top of funnel)")
    if f.get("bottleneck"):
        lines.append(
            f"\nThe biggest leak is at **{f['bottleneck']}**, losing {f['bottleneck_drop_pct']:.0f}% of "
            "customers at that step."
        )
    lines.append(
        "\nNote: these stages are derived from observed transaction behaviour, not a CRM pipeline — "
        "the dataset contains completed orders only."
    )
    action = (
        f"Focus on the {f['bottleneck']} transition — it is the largest single drop-off in the journey."
        if f.get("bottleneck")
        else "Monitor stage conversion over time."
    )
    evidence = [
        _ev(s["stage"], f"{s['count']:,} ({s['step_conversion_pct']:.0f}% step conversion)") for s in f["stages"]
    ]
    return Answer(
        "\n".join(lines),
        evidence,
        action,
        "funnel",
        "medium",
        "deterministic",
        ["Who are my best customers?", "What should I do next?"],
        ["analytics/customers"],
    )


def _answer_action(ctx: AnalyticsContext, insights: list[Insight]) -> Answer:
    if not insights:
        return Answer(
            "Nothing in the data currently clears the materiality threshold for action. "
            "Revenue, margin and customer metrics are all tracking within their normal range.",
            [_ev("Revenue", _money(ctx.totals["revenue"])), _ev("Change", _pct(ctx.deltas.get("revenue")))],
            None,
            "action",
            "medium",
            "deterministic",
            ["How is revenue trending?"],
            ["insights"],
        )
    top = insights[:3]
    lines = ["**Here is what needs your attention, in priority order.**"]
    for i, ins in enumerate(top, 1):
        lines.append(f"\n**{i}. {ins['title']}**")
        lines.append(f"{ins['observation']}")
        lines.append(f"→ {ins['action']}")
    evidence = []
    for ins in top:
        evidence.extend(ins.get("evidence", [])[:2])
    return Answer(
        "\n".join(lines),
        evidence[:6],
        top[0]["action"],
        "action",
        "high",
        "deterministic",
        ["Why is revenue changing?", "Show me unusual behaviour.", "What is the forecast?"],
        ["insights", "decisions"],
    )


def _answer_opportunity(ctx: AnalyticsContext, insights: list[Insight]) -> Answer:
    opps = [i for i in insights if i["category"] == "opportunity"]
    if not opps:
        return _answer_action(ctx, insights)
    top = opps[0]
    lines = [f"**{top['title']}**", "", top["observation"], "", top["interpretation"]]
    if len(opps) > 1:
        lines.append("\n**Other opportunities**")
        for o in opps[1:3]:
            lines.append(f"• {o['title']}")
    return Answer(
        "\n".join(lines),
        top.get("evidence", []),
        top["action"],
        "opportunity",
        "high",
        "deterministic",
        ["What should I do next?", "Which product is growing fastest?"],
        ["insights"],
    )


def _answer_summary(ctx: AnalyticsContext, insights: list[Insight]) -> Answer:
    lines = [
        f"**{_money(ctx.totals['revenue'])} revenue** over {ctx.dataset['window_days']} days "
        f"({ctx.period['start']} → {ctx.period['end']}), {_pct(ctx.deltas.get('revenue'))} versus the previous period."
    ]
    lines.append(
        f"\n• {ctx.totals['orders']:,} orders · AOV {_money(ctx.totals['aov'])} ({_pct(ctx.deltas.get('aov'))})"
        f"\n• {ctx.totals['customers']:,} active customers"
    )
    if ctx.dataset.get("has_profit"):
        lines.append(f"• {_money(ctx.totals['profit'])} gross profit at {ctx.totals['margin_pct']:.1f}% margin")
    regions = ctx.dimensions.get("region", [])
    if regions:
        lines.append(
            f"\n**{regions[0]['name']}** leads at {_money(regions[0]['revenue'])} ({regions[0]['share_pct']:.1f}%)."
        )
    if insights:
        lines.append(f"\n**Top priority:** {insights[0]['title']}")
    action = insights[0]["action"] if insights else "Keep monitoring — no material issues detected."
    evidence = [
        _ev("Revenue", f"{_money(ctx.totals['revenue'])} ({_pct(ctx.deltas.get('revenue'))})"),
        _ev("Orders", f"{ctx.totals['orders']:,}"),
        _ev("AOV", _money(ctx.totals["aov"])),
        _ev("Active customers", f"{ctx.totals['customers']:,}"),
    ]
    return Answer(
        "\n".join(lines),
        evidence,
        action,
        "summary",
        "high",
        "deterministic",
        ["Why is revenue changing?", "Find the biggest opportunity.", "Show me unusual behaviour."],
        ["analytics/overview"],
    )


def _answer_comparison(ctx: AnalyticsContext, question: str) -> Answer:
    dim = detect_dimension(question, "region")
    rows = ctx.dimensions.get(dim, [])
    if len(rows) < 2:
        return _answer_summary(ctx, [])
    lines = [f"**{dim.title()} comparison** for {ctx.period['start']} → {ctx.period['end']}"]
    for r in rows[:6]:
        lines.append(
            f"• {r['name']}: {_money(r['revenue'])} · {r['share_pct']:.1f}% share · {_pct(r.get('growth_pct'))} · AOV {_money(r['aov'])}"
        )
    leader, laggard = rows[0], rows[-1]
    ratio = leader["revenue"] / laggard["revenue"] if laggard["revenue"] else 0
    lines.append(f"\n{leader['name']} generates {ratio:.1f}x the revenue of {laggard['name']}.")
    evidence = [_ev(r["name"], f"{_money(r['revenue'])} · {_pct(r.get('growth_pct'))}") for r in rows[:4]]
    return Answer(
        "\n".join(lines),
        evidence,
        f"Compare the operating model in {leader['name']} against {laggard['name']} to find transferable practices.",
        "comparison",
        "high",
        "deterministic",
        ["Why is revenue changing?", "What should I do next?"],
        [f"analytics/{dim}"],
    )


def ask(ctx: AnalyticsContext, question: str, provider: LLMProvider | None = None) -> Answer:
    """Answer a question, grounded strictly in the supplied analytics context."""
    question = (question or "").strip()
    if not question:
        return Answer(
            "Ask me about revenue, customers, products, regions, anomalies or the forecast.",
            [],
            None,
            "empty",
            "low",
            "deterministic",
            ["Why is revenue changing?", "Find the biggest opportunity."],
            [],
        )

    intent = detect_intent(question)
    insights = generate_insights(ctx, limit=8)

    if provider is not None:
        # An LLM receives the identical grounded context; wording changes, facts do not.
        try:
            system = (
                "You are Falcon Analyst, a sales analytics assistant. Answer ONLY using the JSON analytics "
                "context provided. Never invent numbers. Cite concrete figures. If the context does not "
                "contain the answer, say so plainly. Structure: Answer, Evidence, Recommended Action."
            )
            text = provider.complete(system, question, ctx.as_dict())
            if text and text.strip():
                base = _dispatch(ctx, question, intent, insights)
                return Answer(
                    text.strip(),
                    base.evidence,
                    base.action,
                    intent,
                    "medium",
                    f"llm:{settings.llm_model}",
                    base.followups,
                    base.references,
                )
        except Exception:
            pass

    return _dispatch(ctx, question, intent, insights)


def _dispatch(ctx: AnalyticsContext, question: str, intent: str, insights: list[Insight]) -> Answer:
    if intent == "revenue_change":
        return _answer_revenue_change(ctx)
    if intent == "best_performer":
        return _answer_performer(ctx, question, best=True)
    if intent == "worst_performer":
        return _answer_performer(ctx, question, best=False)
    if intent == "anomaly":
        return _answer_anomaly(ctx)
    if intent == "forecast":
        return _answer_forecast(ctx)
    if intent == "customer":
        return _answer_customer(ctx)
    if intent == "product":
        return _answer_product(ctx)
    if intent == "margin":
        return _answer_margin(ctx)
    if intent == "funnel":
        return _answer_funnel(ctx)
    if intent == "opportunity":
        return _answer_opportunity(ctx, insights)
    if intent == "action":
        return _answer_action(ctx, insights)
    if intent == "comparison":
        return _answer_comparison(ctx, question)
    if intent == "region":
        return _answer_performer(ctx, question, best=True, intent="region")
    return _answer_summary(ctx, insights)


SUGGESTED_PROMPTS = [
    "Why is revenue changing?",
    "Find the biggest opportunity.",
    "Show me unusual behaviour.",
    "What should I do next?",
    "Which region is performing best?",
    "What is the 30-day forecast?",
]
