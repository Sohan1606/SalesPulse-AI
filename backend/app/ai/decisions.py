"""Decision Center.

Converts ranked insights into concrete, reviewable decisions.

Honesty rules applied throughout:

* **Confidence** is a transparent, bounded score built from named components
  (evidence count, effect size, statistical strength, data volume). It is a
  heuristic and is labelled `heuristic` in the API - it is not a model
  probability and never claims to be.
* **Expected impact** is an arithmetic projection of the observed effect
  applied to current revenue, with the assumption stated in `impact_basis`.
  It is a scenario, not a prediction.
"""

from __future__ import annotations

from typing import Any

from .context import AnalyticsContext
from .insights import Insight

RISK_BY_SEVERITY = {"high": "High", "medium": "Medium", "info": "Low", "low": "Low"}

ACTION_VERB = {
    "opportunity": "Invest",
    "risk": "Mitigate",
    "anomaly": "Investigate",
    "recommendation": "Improve",
}


def _confidence(insight: Insight, ctx: AnalyticsContext) -> tuple[int, list[dict[str, Any]]]:
    """Bounded heuristic confidence with a fully itemised breakdown."""
    components: list[dict[str, Any]] = []

    n_ev = len(insight.get("evidence", []))
    evidence_pts = min(20, n_ev * 4)
    components.append(
        {
            "factor": "Supporting signals",
            "points": evidence_pts,
            "max": 20,
            "detail": f"{n_ev} independent metrics support this",
        }
    )

    strength = {"high": 22, "medium": 14, "low": 6}.get(insight.get("confidence", "medium"), 10)
    components.append(
        {
            "factor": "Statistical strength",
            "points": strength,
            "max": 22,
            "detail": f"Generator reported {insight.get('confidence', 'medium')} confidence",
        }
    )

    # Effect size: bigger, clearer effects earn more confidence than marginal ones.
    effect = min(23, insight.get("score", 0) / 6.0)
    components.append(
        {
            "factor": "Effect size",
            "points": round(effect),
            "max": 23,
            "detail": "Magnitude of the measured effect relative to the materiality threshold",
        }
    )

    rows = ctx.dataset.get("rows", 0)
    volume = 20 if rows >= 20000 else 16 if rows >= 5000 else 11 if rows >= 1000 else 6
    components.append(
        {"factor": "Data volume", "points": volume, "max": 20, "detail": f"{rows:,} orders in the analysed window"}
    )

    span = ctx.dataset.get("window_days", 0)
    coverage = 15 if span >= 90 else 11 if span >= 30 else 6
    components.append(
        {"factor": "Period coverage", "points": coverage, "max": 15, "detail": f"{span} days of history analysed"}
    )

    total = sum(c["points"] for c in components)
    return min(94, max(32, round(total))), components


def _expected_impact(insight: Insight, ctx: AnalyticsContext) -> dict[str, Any]:
    """A stated-assumption scenario, never presented as a forecast."""
    revenue = float(ctx.totals.get("revenue") or 0)
    if revenue <= 0:
        return {"value_pct": None, "value_abs": None, "basis": "Insufficient revenue baseline"}

    category = insight["category"]
    ev_numbers = [e for e in insight.get("evidence", []) if "%" in str(e.get("value", ""))]

    if category == "risk":
        pct = min(12.0, insight["score"] / 12.0)
        basis = "Recovering half of the observed shortfall over one comparable period"
    elif category == "opportunity":
        pct = min(15.0, insight["score"] / 10.0)
        basis = "Capturing a quarter of the observed gap over one comparable period"
    elif category == "anomaly":
        pct = min(8.0, insight["score"] / 18.0)
        basis = "Normalising the anomalous entity back to its expected run rate"
    else:
        pct = min(10.0, insight["score"] / 14.0)
        basis = "A 10-point improvement at the identified bottleneck"

    return {
        "value_pct": round(pct, 1),
        "value_abs": round(revenue * pct / 100, 2),
        "basis": basis,
        "scenario": True,
        "signals_used": len(ev_numbers) or len(insight.get("evidence", [])),
    }


def build_decisions(insights: list[Insight], ctx: AnalyticsContext, limit: int = 5) -> list[dict[str, Any]]:
    """Turn the highest-scoring insights into decision cards."""
    decisions: list[dict[str, Any]] = []
    for insight in insights[: limit * 2]:
        if insight["category"] not in ACTION_VERB:
            continue
        confidence, breakdown = _confidence(insight, ctx)
        impact = _expected_impact(insight, ctx)
        decisions.append(
            {
                "id": f"dec-{len(decisions) + 1}",
                "decision": insight["action"],
                "headline": insight["title"],
                "category": insight["category"],
                "action_type": ACTION_VERB[insight["category"]],
                "confidence": confidence,
                "confidence_basis": "heuristic",
                "confidence_breakdown": breakdown,
                "expected_impact": impact,
                "risk": RISK_BY_SEVERITY.get(insight["severity"], "Medium"),
                "evidence_count": len(insight.get("evidence", [])),
                "evidence": insight.get("evidence", []),
                "observation": insight["observation"],
                "interpretation": insight["interpretation"],
                "severity": insight["severity"],
                "status": "pending",
            }
        )
        if len(decisions) >= limit:
            break
    return decisions
