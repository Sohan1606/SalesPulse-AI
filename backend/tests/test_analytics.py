"""Analytics engine: verifies the maths, not just that it runs."""

from __future__ import annotations

import pandas as pd
import pytest
from app.analytics import engine as E


class TestPeriods:
    def test_previous_period_is_same_length_and_adjacent(self, clean_df):
        current, previous = E.resolve_period(clean_df, 90)
        assert current.days == previous.days == 90
        assert previous.end + pd.Timedelta(days=1) == current.start

    def test_period_respects_explicit_range(self, clean_df):
        filters = {"start": "2024-03-01", "end": "2024-03-31"}
        current, _ = E.resolve_period(clean_df, None, filters)
        assert current.start.date().isoformat() == "2024-03-01"
        assert current.days == 31


class TestCoreMetrics:
    def test_revenue_matches_sum(self, clean_df):
        m = E.core_metrics(clean_df)
        assert m["revenue"] == pytest.approx(float(clean_df["revenue"].sum()), rel=1e-6)

    def test_aov_is_revenue_over_orders(self, clean_df):
        m = E.core_metrics(clean_df)
        assert m["aov"] == pytest.approx(m["revenue"] / m["orders"], rel=1e-6)

    def test_margin_matches_profit_ratio(self, clean_df):
        m = E.core_metrics(clean_df)
        assert m["margin_pct"] == pytest.approx(m["profit"] / m["revenue"] * 100, rel=1e-6)

    def test_empty_frame_returns_zeros_not_errors(self, clean_df):
        m = E.core_metrics(clean_df.iloc[0:0])
        assert m["revenue"] == 0.0 and m["orders"] == 0


class TestGrowth:
    def test_known_doubling_is_detected(self, clean_df):
        """The fixture doubles daily volume in the second half of the year."""
        current, previous = E.resolve_period(clean_df, 180)
        cur = E.core_metrics(E.slice_period(clean_df, current))
        prev = E.core_metrics(E.slice_period(clean_df, previous))
        change = E._safe_pct_change(cur["revenue"], prev["revenue"])
        assert change == pytest.approx(100.0, abs=3.0)

    def test_pct_change_handles_zero_baseline(self):
        assert E._safe_pct_change(100.0, 0.0) is None
        assert E._safe_pct_change(100.0, 50.0) == pytest.approx(100.0)


class TestFilters:
    def test_region_filter_reduces_and_partitions(self, clean_df):
        north = E.apply_filters(clean_df, {"region": "North"})
        south = E.apply_filters(clean_df, {"region": "South"})
        assert len(north) + len(south) == len(clean_df)
        assert set(north["region"].unique()) == {"North"}

    def test_unknown_filter_key_is_ignored(self, clean_df):
        assert len(E.apply_filters(clean_df, {"nonsense": "value"})) == len(clean_df)

    def test_all_sentinel_is_a_noop(self, clean_df):
        assert len(E.apply_filters(clean_df, {"region": "all"})) == len(clean_df)


class TestBreakdown:
    def test_shares_sum_to_100(self, clean_df):
        rows = E.breakdown(clean_df, "region")
        assert sum(r["share_pct"] for r in rows) == pytest.approx(100.0, abs=0.2)

    def test_sorted_by_revenue_descending(self, demo_df):
        rows = E.breakdown(demo_df, "region")
        revenues = [r["revenue"] for r in rows]
        assert revenues == sorted(revenues, reverse=True)

    def test_growth_computed_against_previous(self, clean_df):
        current, previous = E.resolve_period(clean_df, 180)
        rows = E.breakdown(E.slice_period(clean_df, current), "region", E.slice_period(clean_df, previous))
        assert all(r["growth_pct"] is not None for r in rows)


class TestKpis:
    def test_returns_four_kpis_with_required_fields(self, clean_df):
        current, previous = E.resolve_period(clean_df, 90)
        kpis = E.kpi_block(E.slice_period(clean_df, current), E.slice_period(clean_df, previous), current)
        assert len(kpis) == 4
        for k in kpis:
            assert {"key", "label", "value", "format", "change_pct", "context"} <= set(k)

    def test_revenue_kpi_matches_engine_total(self, clean_df):
        current, previous = E.resolve_period(clean_df, 90)
        cur = E.slice_period(clean_df, current)
        kpis = E.kpi_block(cur, E.slice_period(clean_df, previous), current)
        revenue_kpi = next(k for k in kpis if k["key"] == "revenue")
        assert revenue_kpi["value"] == pytest.approx(E.core_metrics(cur)["revenue"])


class TestFunnel:
    def test_stages_are_monotonically_decreasing(self, demo_df):
        """A funnel that goes back up is unreadable."""
        current, _ = E.resolve_period(demo_df, 90)
        funnel = E.sales_funnel(E.slice_period(demo_df, current))
        counts = [s["count"] for s in funnel["stages"]]
        assert counts == sorted(counts, reverse=True)

    def test_identifies_a_bottleneck(self, demo_df):
        current, _ = E.resolve_period(demo_df, 90)
        funnel = E.sales_funnel(E.slice_period(demo_df, current))
        assert funnel["bottleneck"] in {s["stage"] for s in funnel["stages"]}

    def test_every_stage_has_a_definition(self, demo_df):
        current, _ = E.resolve_period(demo_df, 90)
        funnel = E.sales_funnel(E.slice_period(demo_df, current))
        assert all(s["definition"] for s in funnel["stages"])


class TestProducts:
    def test_quadrants_are_valid(self, demo_df):
        current, previous = E.resolve_period(demo_df, 90)
        data = E.product_analytics(E.slice_period(demo_df, current), E.slice_period(demo_df, previous))
        valid = {"Stars", "Growth Opportunities", "Cash Cows", "Underperformers", "Insufficient history"}
        assert {m["quadrant"] for m in data["matrix"]} <= valid

    def test_quadrant_assignment_respects_medians(self, demo_df):
        current, previous = E.resolve_period(demo_df, 90)
        data = E.product_analytics(E.slice_period(demo_df, current), E.slice_period(demo_df, previous))
        rev_med = data["thresholds"]["revenue_median"]
        growth_med = data["thresholds"]["growth_median"]
        for m in data["matrix"]:
            if m["quadrant"] == "Stars":
                assert m["revenue"] >= rev_med and m["growth_pct"] >= growth_med


class TestCustomers:
    def test_new_plus_returning_equals_active(self, demo_df):
        current, previous = E.resolve_period(demo_df, 90)
        data = E.customer_analytics(demo_df, E.slice_period(demo_df, current), E.slice_period(demo_df, previous))
        m = data["metrics"]
        assert m["new_customers"] + m["returning_customers"] == m["active_customers"]

    def test_repeat_rate_within_bounds(self, demo_df):
        current, previous = E.resolve_period(demo_df, 90)
        data = E.customer_analytics(demo_df, E.slice_period(demo_df, current), E.slice_period(demo_df, previous))
        assert 0 <= data["metrics"]["repeat_rate_pct"] <= 100


class TestPartialPeriodHandling:
    """A partially-covered trailing bucket must never be plotted as a full one.

    Weekly/monthly resampling creates a final bucket that may hold only a few
    days. Charted at face value it renders as a cliff to near-zero, which reads
    as a revenue collapse rather than a calendar artefact.
    """

    @staticmethod
    def _flat_frame(start: str, end: str) -> pd.DataFrame:
        """A constant $1,000/day series: any bucket that is not a multiple of
        the daily rate is necessarily partially covered."""
        dates = pd.date_range(start, end, freq="D")
        return pd.DataFrame(
            {
                "order_date": dates,
                "revenue": [1000.0] * len(dates),
                "order_id": [f"O{i}" for i in range(len(dates))],
                "quantity": [1] * len(dates),
            }
        )

    @pytest.mark.parametrize(
        "start,end",
        [
            ("2024-01-01", "2024-03-06"),  # Mon -> Wed  (partial tail)
            ("2024-01-03", "2024-03-03"),  # Wed -> Sun  (partial head)
            ("2024-01-02", "2024-03-05"),  # Tue -> Tue  (both partial)
            ("2024-01-01", "2024-03-04"),  # Mon -> Mon
        ],
    )
    def test_every_weekly_bucket_is_fully_covered(self, start, end):
        series = E.timeseries(self._flat_frame(start, end), freq="W", period_end=pd.Timestamp(end))
        assert series, "expected weekly buckets"
        # W-MON is right-closed (labelled by week end), so both edges can be
        # partial. A partial bucket would show less than the full 7 x $1,000.
        assert all(p["value"] == pytest.approx(7000.0) for p in series)

    def test_every_monthly_bucket_is_fully_covered(self):
        series = E.timeseries(
            self._flat_frame("2024-01-15", "2024-06-10"),
            freq="M",
            period_end=pd.Timestamp("2024-06-10"),
        )
        assert series
        # Partial January and June are dropped; the rest match their day counts.
        assert [p["date"] for p in series] == ["2024-02-01", "2024-03-01", "2024-04-01", "2024-05-01"]
        for point in series:
            days = pd.Timestamp(point["date"]).days_in_month
            assert point["value"] == pytest.approx(days * 1000.0)

    def test_daily_granularity_is_untouched(self, clean_df):
        assert len(E.timeseries(clean_df, freq="D")) > 0

    def test_kpi_totals_ignore_chart_trimming(self, demo_df):
        """Trimming affects the chart series only, never the headline totals."""
        period, previous = E.resolve_period(demo_df, 90)
        current = E.slice_period(demo_df, period)
        perf = E.revenue_performance(current, E.slice_period(demo_df, previous), period)
        assert perf["current_total"] == pytest.approx(E.core_metrics(current)["revenue"])


def test_timeseries_covers_every_day(clean_df):
    series = E.timeseries(clean_df, freq="D")
    dates = [p["date"] for p in series]
    assert len(dates) == len(set(dates))
    assert dates == sorted(dates)


def test_contribution_shares_are_sane(demo_df):
    current, previous = E.resolve_period(demo_df, 90)
    drivers = E.contribution_drivers(E.slice_period(demo_df, current), E.slice_period(demo_df, previous), "region")
    assert drivers
    assert all("delta" in d and "share_of_change_pct" in d for d in drivers)
