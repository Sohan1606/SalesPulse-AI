"""Insight generation.

A rule-based *analytical* engine, not a text template bank. Each generator
inspects the computed context, decides whether the evidence clears a
materiality threshold, and only then emits an insight carrying the numbers
that triggered it.

Every insight is structured as:

    observation      what the data shows (facts + figures)
    interpretation   why it is happening / why it matters
    action           the specific recommended next step
    evidence[]       the concrete metric values behind the claim

Insights are scored and ranked so the UI can show what matters most first.
This is deterministic and explainable by design; `ai/reasoner.py` documents
how an LLM would slot in on top of the same context.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .context import AnalyticsContext

Insight = dict[str, Any]

# Materiality thresholds - deliberately explicit so the logic is auditable.
MIN_REVENUE_CHANGE_PCT = 3.0
MIN_CONCENTRATION_PCT = 35.0
MIN_SEGMENT_AOV_GAP_PCT = 20.0
MIN_DECLINE_PCT = -5.0


def _money(v: float) -> str:
    v = float(v or 0)
    if abs(v) >= 1_000_000:
        return f"${v / 1_000_000:.2f}M"
    if abs(v) >= 1_000:
        return f"${v / 1_000:.1f}K"
    return f"${v:,.0f}"


def _pct(v: float | None) -> str:
    return "n/a" if v is None else f"{v:+.1f}%"


def _insight(
    category: str,
    severity: str,
    title: str,
    observation: str,
    interpretation: str,
    action: str,
    evidence: list[dict[str, Any]],
    score: float,
    confidence: str = "medium",
    basis: str = "computed",
) -> Insight:
    return {
        "category": category,
        "severity": severity,
        "title": title,
        "observation": observation,
        "interpretation": interpretation,
        "action": action,
        "evidence": evidence,
        "score": round(score, 2),
        "confidence": confidence,
        "basis": basis,
    }


def _revenue_trend(ctx: AnalyticsContext) -> list[Insight]:
    change = ctx.deltas.get("revenue")
    if change is None or abs(change) < MIN_REVENUE_CHANGE_PCT:
        return []
    up = change > 0
    drivers = [d for d in ctx.drivers.get("region", []) if d["delta"] != 0][:2]
    seg_drivers = [d for d in ctx.drivers.get("segment", []) if d["delta"] != 0][:1]

    driver_text = (
        ", ".join(f"{d['name']} ({_pct(d['growth_pct'])}, {_money(d['delta'])})" for d in drivers)
        or "no single dominant region"
    )
    evidence = [
        {"label": "Current period revenue", "value": _money(ctx.totals["revenue"])},
        {"label": "Previous period revenue", "value": _money(ctx.previous_totals["revenue"])},
        {"label": "Absolute change", "value": _money(ctx.deltas.get("revenue_abs", 0))},
    ] + [
        {
            "label": f"{d['name']} contribution",
            "value": f"{_money(d['delta'])} ({d['share_of_change_pct']}% of the change)",
        }
        for d in drivers
        if d.get("share_of_change_pct") is not None
    ]

    interpretation = (
        f"Growth is concentrated rather than broad-based: {driver_text} account for most of the movement."
        if up
        else f"The decline is led by {driver_text}, so the problem is localised rather than systemic."
    )
    if seg_drivers:
        s = seg_drivers[0]
        interpretation += f" The {s['name']} segment moved {_money(s['delta'])} ({_pct(s['growth_pct'])})."

    action = (
        f"Protect the momentum: shift budget and inventory toward {drivers[0]['name'] if drivers else 'the leading region'} "
        "and document what worked so it can be repeated elsewhere."
        if up
        else f"Run a root-cause review on {drivers[0]['name'] if drivers else 'the weakest region'} this week: "
        "check pipeline coverage, pricing changes and any fulfilment issues."
    )
    return [
        _insight(
            "opportunity" if up else "risk",
            "info" if up else ("high" if change < -10 else "medium"),
            f"Revenue is {'up' if up else 'down'} {abs(change):.1f}% period over period",
            f"Revenue reached {_money(ctx.totals['revenue'])} in {ctx.period['start']} to {ctx.period['end']}, "
            f"{_pct(change)} versus {_money(ctx.previous_totals['revenue'])} in the previous {ctx.dataset['window_days']} days.",
            interpretation,
            action,
            evidence,
            score=abs(change) * 1.5 + (0 if up else 12),
            confidence="high",
        )
    ]


def _concentration_risk(ctx: AnalyticsContext) -> list[Insight]:
    out: list[Insight] = []
    for dim, label in (("region", "region"), ("product", "product"), ("segment", "segment")):
        rows = ctx.dimensions.get(dim, [])
        if len(rows) < 3:
            continue
        top = rows[0]
        if top["share_pct"] < MIN_CONCENTRATION_PCT:
            continue
        out.append(
            _insight(
                "risk",
                "medium" if top["share_pct"] < 50 else "high",
                f"{top['share_pct']:.0f}% of revenue depends on one {label}",
                f"{top['name']} generates {_money(top['revenue'])}, which is {top['share_pct']:.1f}% of revenue in this period.",
                f"Concentration at this level means a shock to {top['name']} flows almost directly to the top line. "
                f"The next-largest {label} contributes only {rows[1]['share_pct']:.1f}%.",
                f"Set an early-warning threshold on {top['name']} and build a named growth plan for the "
                f"second and third {label}s to reduce single-point exposure.",
                [
                    {"label": f"Top {label}", "value": f"{top['name']} - {_money(top['revenue'])}"},
                    {"label": "Share of revenue", "value": f"{top['share_pct']:.1f}%"},
                    {"label": f"Second {label}", "value": f"{rows[1]['name']} - {rows[1]['share_pct']:.1f}%"},
                ],
                score=top["share_pct"] * 0.8,
                confidence="high",
            )
        )
        break  # one concentration insight is enough; avoid flooding the feed
    return out


def _declining_entities(ctx: AnalyticsContext) -> list[Insight]:
    out: list[Insight] = []
    for dim, label in (("region", "Region"), ("product", "Product"), ("category", "Category")):
        rows = [
            r
            for r in ctx.dimensions.get(dim, [])
            if r.get("growth_pct") is not None and r["growth_pct"] <= MIN_DECLINE_PCT and r["share_pct"] >= 4
        ]
        if not rows:
            continue
        worst = min(rows, key=lambda r: r["growth_pct"])
        lost = (worst.get("prev_revenue") or 0) - worst["revenue"]
        out.append(
            _insight(
                "risk",
                "high" if worst["growth_pct"] <= -20 else "medium",
                f"{label} {worst['name']} declined {abs(worst['growth_pct']):.1f}%",
                f"{worst['name']} fell from {_money(worst.get('prev_revenue') or 0)} to {_money(worst['revenue'])}, "
                f"a loss of {_money(lost)} while still carrying {worst['share_pct']:.1f}% of revenue.",
                f"A double-digit fall in a {label.lower()} of this size is unlikely to be noise. It is either demand "
                "softening, a competitive loss, or an execution gap in coverage.",
                f"Assign an owner to {worst['name']} and review pipeline, pricing and rep coverage before the next cycle. "
                f"Recovering half of the {_money(lost)} shortfall would restore roughly "
                f"{abs(lost) / 2 / max(1, ctx.totals['revenue']) * 100:.1f}% of total revenue.",
                [
                    {"label": "Current", "value": _money(worst["revenue"])},
                    {"label": "Previous", "value": _money(worst.get("prev_revenue") or 0)},
                    {"label": "Change", "value": _pct(worst["growth_pct"])},
                    {"label": "Share of revenue", "value": f"{worst['share_pct']:.1f}%"},
                ],
                score=abs(worst["growth_pct"]) * 1.2 + worst["share_pct"],
                confidence="high",
            )
        )
    return out[:2]


def _segment_value_gap(ctx: AnalyticsContext) -> list[Insight]:
    segs = [s for s in ctx.dimensions.get("segment", []) if s.get("aov")]
    if len(segs) < 2:
        return []
    best = max(segs, key=lambda s: s["aov"])
    worst = min(segs, key=lambda s: s["aov"])
    if worst["aov"] <= 0:
        return []
    gap = (best["aov"] - worst["aov"]) / worst["aov"] * 100
    if gap < MIN_SEGMENT_AOV_GAP_PCT:
        return []
    return [
        _insight(
            "opportunity",
            "info",
            f"{best['name']} orders are worth {gap:.0f}% more than {worst['name']}",
            f"Average order value is {_money(best['aov'])} for {best['name']} versus {_money(worst['aov'])} for {worst['name']}, "
            f"across {best['orders']:,} and {worst['orders']:,} orders respectively.",
            f"{best['name']} buyers commit to larger baskets, so each incremental {best['name']} order is worth "
            f"{_money(best['aov'] - worst['aov'])} more than a {worst['name']} order at the same acquisition cost.",
            f"Rebalance acquisition spend toward {best['name']} and test a bundle or minimum-order incentive "
            f"to lift {worst['name']} basket size.",
            [
                {"label": f"{best['name']} AOV", "value": _money(best["aov"])},
                {"label": f"{worst['name']} AOV", "value": _money(worst["aov"])},
                {"label": "Gap", "value": f"{gap:.1f}%"},
                {"label": f"{best['name']} revenue share", "value": f"{best['share_pct']:.1f}%"},
            ],
            score=gap * 0.7,
            confidence="high",
        )
    ]


def _anomaly_insights(ctx: AnalyticsContext) -> list[Insight]:
    out: list[Insight] = []
    for ent in ctx.entity_anomalies[:2]:
        if ent.get("deviation_pct") is None:
            continue
        spike = ent["direction"] == "spike"
        out.append(
            _insight(
                "anomaly",
                "medium" if abs(ent["z_score"]) < 3.5 else "high",
                f"{ent['entity']} {'spiked' if spike else 'dropped'} {abs(ent['deviation_pct']):.0f}% in the week of {ent['date']}",
                f"Weekly revenue for {ent['entity']} was {_money(ent['value'])} against an expected {_money(ent['expected'] or 0)} "
                f"(z-score {ent['z_score']}).",
                f"A deviation of this size is {'well ' if abs(ent['z_score']) > 3 else ''}outside the product's normal weekly range, "
                f"so it reflects a real change in demand rather than routine fluctuation."
                + (
                    " Sustained demand at this level will pull forward stock cover."
                    if spike
                    else " Left unaddressed this becomes a revenue gap."
                ),
                (
                    f"Verify stock cover for {ent['entity']} and decide whether to raise the allocation before the next cycle."
                    if spike
                    else f"Check availability, pricing and fulfilment for {ent['entity']} - short-term supply or listing issues are the usual cause."
                ),
                [
                    {"label": "Actual", "value": _money(ent["value"])},
                    {"label": "Expected", "value": _money(ent["expected"] or 0)},
                    {"label": "Deviation", "value": f"{ent['deviation_pct']:+.1f}%"},
                    {"label": "Z-score", "value": str(ent["z_score"])},
                ],
                score=abs(ent["z_score"]) * 9,
                confidence="medium",
                basis="rolling z-score on weekly revenue",
            )
        )
    summary = ctx.anomalies.get("summary", {})
    if summary.get("high_severity", 0) >= 2:
        out.append(
            _insight(
                "anomaly",
                "medium",
                f"{summary['high_severity']} high-severity revenue anomalies detected",
                f"Across {summary.get('periods_analysed', 0)} periods, {summary.get('total', 0)} anomalies were flagged "
                f"({summary.get('spikes', 0)} spikes, {summary.get('drops', 0)} drops), "
                f"{summary.get('confirmed_by_both', 0)} confirmed by both detection methods.",
                "Clustered anomalies usually indicate either a promotional calendar effect or an unstable data feed. "
                "Both change how the trend should be read.",
                "Review the flagged dates against your campaign calendar; anything unexplained should be traced back to the source system.",
                [
                    {"label": "Total anomalies", "value": str(summary.get("total", 0))},
                    {"label": "High severity", "value": str(summary.get("high_severity", 0))},
                    {"label": "Confirmed by both methods", "value": str(summary.get("confirmed_by_both", 0))},
                ],
                score=summary["high_severity"] * 8,
                confidence="medium",
                basis="rolling z-score + isolation forest",
            )
        )
    return out


def _product_opportunities(ctx: AnalyticsContext) -> list[Insight]:
    matrix = ctx.products.get("matrix", [])
    stars = [m for m in matrix if m["quadrant"] == "Stars"]
    growth = [m for m in matrix if m["quadrant"] == "Growth Opportunities"]
    out: list[Insight] = []
    if growth:
        best = max(growth, key=lambda m: m["growth_pct"] or 0)
        out.append(
            _insight(
                "opportunity",
                "info",
                f"{best['name']} is growing {best['growth_pct']:.0f}% from a small base",
                f"{best['name']} generated {_money(best['revenue'])} ({best['share_pct']:.1f}% of revenue) "
                f"while growing {_pct(best['growth_pct'])} - above the {ctx.products['thresholds']['growth_median']:.1f}% median.",
                "High growth on a low base is the clearest scale signal available: demand is proven but the product is "
                "not yet getting proportional investment.",
                f"Give {best['name']} dedicated campaign budget and confirm supply can absorb a step change in volume.",
                [
                    {"label": "Revenue", "value": _money(best["revenue"])},
                    {"label": "Growth", "value": _pct(best["growth_pct"])},
                    {"label": "Median growth", "value": f"{ctx.products['thresholds']['growth_median']:.1f}%"},
                    {"label": "Units", "value": f"{best['units']:,}"},
                ],
                score=(best["growth_pct"] or 0) * 0.8 + 10,
                confidence="high",
            )
        )
    if stars:
        top = max(stars, key=lambda m: m["revenue"])
        out.append(
            _insight(
                "opportunity",
                "info",
                f"{top['name']} is a star performer",
                f"{top['name']} combines {_money(top['revenue'])} of revenue with {_pct(top['growth_pct'])} growth, "
                f"placing it above the median on both axes.",
                "Products in this quadrant carry both scale and momentum, which makes them the safest place to add "
                "inventory and sales attention.",
                f"Protect availability for {top['name']} and use it as the anchor product in the next campaign cycle.",
                [
                    {"label": "Revenue", "value": _money(top["revenue"])},
                    {"label": "Growth", "value": _pct(top["growth_pct"])},
                    {"label": "Revenue share", "value": f"{top['share_pct']:.1f}%"},
                ],
                score=(top["growth_pct"] or 0) * 0.5 + top["share_pct"],
                confidence="high",
            )
        )
    return out


def _customer_insights(ctx: AnalyticsContext) -> list[Insight]:
    m = ctx.customers.get("metrics", {})
    if not m:
        return []
    out: list[Insight] = []
    repeat = m.get("repeat_rate_pct")
    if repeat is not None and repeat < 25 and m.get("active_customers", 0) > 30:
        out.append(
            _insight(
                "risk",
                "medium",
                f"Only {repeat:.0f}% of customers ordered more than once",
                f"{m['active_customers']:,} customers were active this period but just {repeat:.1f}% placed a repeat order. "
                f"Average customer value is {_money(m.get('avg_customer_value', 0))}.",
                "A low repeat rate means growth depends on constantly buying new customers, which caps margin as "
                "acquisition costs rise.",
                "Launch a post-purchase follow-up for first-time buyers within 30 days and measure the lift in second orders.",
                [
                    {"label": "Repeat rate", "value": f"{repeat:.1f}%"},
                    {"label": "Active customers", "value": f"{m['active_customers']:,}"},
                    {"label": "Avg customer value", "value": _money(m.get("avg_customer_value", 0))},
                ],
                score=(30 - repeat) * 2,
                confidence="high",
            )
        )
    champions = [o for o in ctx.customers.get("opportunities", []) if o["quadrant"] == "High value, low frequency"]
    if len(champions) >= 3:
        total = sum(c["revenue"] for c in champions)
        out.append(
            _insight(
                "opportunity",
                "info",
                f"{len(champions)} high-value accounts buy infrequently",
                f"These accounts contributed {_money(total)} across only {sum(c['orders'] for c in champions)} orders "
                f"(top quartile by value, below the frequency cut-off of {ctx.customers['thresholds']['frequency_p60']:.0f} orders).",
                "High spend with low frequency usually signals episodic or project-based buying - the largest and "
                "cheapest source of incremental revenue in the base.",
                "Put these accounts on a scheduled check-in cadence and test a replenishment or renewal offer.",
                [
                    {"label": "Accounts", "value": str(len(champions))},
                    {"label": "Combined revenue", "value": _money(total)},
                    {"label": "Value threshold (p75)", "value": _money(ctx.customers["thresholds"]["value_p75"])},
                ],
                score=min(60, total / max(1, ctx.totals["revenue"]) * 300),
                confidence="medium",
            )
        )
    return out


def _funnel_insight(ctx: AnalyticsContext) -> list[Insight]:
    f = ctx.funnel
    if not f.get("bottleneck") or not f.get("stages"):
        return []
    stages = f["stages"]
    idx = next((i for i, s in enumerate(stages) if s["stage"] == f["bottleneck"]), None)
    if idx is None or idx == 0:
        return []
    prev_stage, stage = stages[idx - 1], stages[idx]
    return [
        _insight(
            "recommendation",
            "medium",
            f"Biggest drop-off: {prev_stage['stage']} to {stage['stage']}",
            f"{prev_stage['count']:,} customers reach {prev_stage['stage']} but only {stage['count']:,} reach "
            f"{stage['stage']} - a {f['bottleneck_drop_pct']:.0f}% drop-off.",
            f"This is the largest single leak in the observed journey. {stage['definition']}.",
            f"Target this transition first: a 10-point improvement here would convert roughly "
            f"{int(prev_stage['count'] * 0.1):,} more customers into {stage['stage'].lower()}.",
            [
                {"label": prev_stage["stage"], "value": f"{prev_stage['count']:,}"},
                {"label": stage["stage"], "value": f"{stage['count']:,}"},
                {"label": "Drop-off", "value": f"{f['bottleneck_drop_pct']:.1f}%"},
            ],
            score=f["bottleneck_drop_pct"] * 0.6,
            confidence="medium",
            basis="derived from transaction behaviour",
        )
    ]


def _forecast_insight(ctx: AnalyticsContext) -> list[Insight]:
    fc = ctx.forecast
    if not fc or fc.get("expected_change_pct") is None:
        return []
    change = fc["expected_change_pct"]
    if abs(change) < 3:
        return []
    down = change < 0
    mape = (fc.get("metrics") or {}).get("mape")
    return [
        _insight(
            "risk" if down else "opportunity",
            "high" if down and change < -10 else "medium" if down else "info",
            f"Next 30 days projected {_pct(change)} versus the last 30",
            f"The {fc['model'].replace('_', ' ')} model projects {_money(fc['projected_revenue'])} over the next "
            f"{fc['horizon_days']} days against {_money(fc['last_30d_revenue'])} in the trailing 30 days.",
            "This is a baseline statistical forecast driven by recent trend and weekly seasonality; it does not know "
            "about planned campaigns or one-off deals."
            + (
                f" Backtested error is {mape:.1f}% MAPE, so treat the direction as more reliable than the exact figure."
                if mape
                else ""
            ),
            (
                "Pull forward pipeline activity and confirm Q-end coverage now, while there is still time to close the gap."
                if down
                else "Confirm inventory and staffing can support the projected volume before it arrives."
            ),
            [
                {"label": "Projected (30d)", "value": _money(fc["projected_revenue"])},
                {"label": "Trailing 30d", "value": _money(fc["last_30d_revenue"])},
                {"label": "Expected change", "value": _pct(change)},
                {"label": "Model", "value": fc["model"].replace("_", " ")},
            ]
            + ([{"label": "Backtest MAPE", "value": f"{mape:.1f}%"}] if mape else []),
            score=abs(change) * 1.1 + (10 if down else 0),
            confidence="medium",
            basis=f"{fc['model']} (baseline forecast)",
        )
    ]


GENERATORS: list[Callable[[AnalyticsContext], list[Insight]]] = [
    _revenue_trend,
    _declining_entities,
    _anomaly_insights,
    _product_opportunities,
    _segment_value_gap,
    _customer_insights,
    _concentration_risk,
    _funnel_insight,
    _forecast_insight,
]


def generate_insights(ctx: AnalyticsContext, limit: int = 12) -> list[Insight]:
    """Run every generator, rank by materiality, return the top N."""
    out: list[Insight] = []
    for gen in GENERATORS:
        try:
            out.extend(gen(ctx))
        except Exception:
            continue
    out.sort(key=lambda i: i["score"], reverse=True)
    for i, item in enumerate(out):
        item["rank"] = i + 1
    return out[:limit]


SEVERITY_ORDER = {"high": 0, "medium": 1, "info": 2, "low": 3}
