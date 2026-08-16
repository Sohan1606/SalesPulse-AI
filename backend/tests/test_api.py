"""API contract, error handling and the AI layer end-to-end."""

from __future__ import annotations

import io

import pytest

PREFIX = "/api/v1"


class TestHealth:
    def test_health_reports_components(self, client):
        r = client.get(f"{PREFIX}/health")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] in {"healthy", "degraded"}
        assert {"api", "database", "analytics_engine", "ml_service"} <= set(body["components"])

    def test_monitoring_exposes_metrics(self, client):
        body = client.get(f"{PREFIX}/monitoring").json()
        assert "api" in body and "uptime_seconds" in body


DEMO = "demo-sales"


class TestAnalyticsEndpoints:
    """Every request pins dataset_id so results never depend on which dataset
    a previously-executed test happened to leave active."""

    @pytest.mark.parametrize(
        "path",
        [
            "/analytics/overview",
            "/analytics/sales",
            "/analytics/customers",
            "/analytics/products",
            "/analytics/filters",
        ],
    )
    def test_returns_200(self, client, path):
        r = client.get(f"{PREFIX}{path}", params={"window": 90, "dataset_id": DEMO})
        assert r.status_code == 200

    def test_overview_shape(self, client):
        body = client.get(f"{PREFIX}/analytics/overview", params={"window": 90, "dataset_id": DEMO}).json()
        assert len(body["kpis"]) == 4
        assert "revenue_performance" in body and "funnel" in body
        assert body["has_data"] is True

    def test_filters_reduce_revenue(self, client):
        total = client.get(f"{PREFIX}/analytics/sales", params={"window": 90, "dataset_id": DEMO}).json()
        options = client.get(f"{PREFIX}/analytics/filters", params={"dataset_id": DEMO}).json()["options"]
        regions = options["region"]
        assert len(regions) > 1, "demo dataset must span multiple regions"
        filtered = client.get(
            f"{PREFIX}/analytics/sales",
            params={"window": 90, "region": regions[0], "dataset_id": DEMO},
        ).json()
        assert filtered["metrics"]["revenue"] < total["metrics"]["revenue"]

    def test_window_affects_result(self, client):
        small = client.get(f"{PREFIX}/analytics/sales", params={"window": 7, "dataset_id": DEMO}).json()
        large = client.get(f"{PREFIX}/analytics/sales", params={"window": 90, "dataset_id": DEMO}).json()
        assert large["metrics"]["revenue"] > small["metrics"]["revenue"]


class TestForecastEndpoint:
    @pytest.mark.parametrize("horizon", [7, 30, 90])
    def test_horizons(self, client, horizon):
        body = client.get(f"{PREFIX}/forecast", params={"horizon": horizon}).json()
        assert len(body["forecast"]) == horizon
        assert body["is_baseline"] is True

    def test_rejects_out_of_range_horizon(self, client):
        r = client.get(f"{PREFIX}/forecast", params={"horizon": 9999})
        assert r.status_code == 422
        assert r.json()["code"] == "validation_error"

    def test_summary_is_consistent(self, client):
        body = client.get(f"{PREFIX}/forecast", params={"horizon": 30}).json()
        total = sum(p["value"] for p in body["forecast"])
        assert body["summary"]["projected_total"] == pytest.approx(total, rel=1e-3)


class TestInsights:
    def test_insights_have_full_reasoning(self, client):
        body = client.get(f"{PREFIX}/insights", params={"window": 90}).json()
        assert body["insights"]
        for item in body["insights"]:
            assert item["observation"] and item["interpretation"] and item["action"]
            assert item["category"] in {"risk", "opportunity", "anomaly", "recommendation"}
            assert item["evidence"]

    def test_insights_ranked_by_score(self, client):
        items = client.get(f"{PREFIX}/insights", params={"window": 90}).json()["insights"]
        scores = [i["score"] for i in items]
        assert scores == sorted(scores, reverse=True)

    def test_engine_is_labelled(self, client):
        body = client.get(f"{PREFIX}/insights").json()
        assert body["engine"] == "deterministic-analytics"


class TestDecisions:
    def test_decisions_carry_evidence_and_caveats(self, client):
        body = client.get(f"{PREFIX}/decisions", params={"window": 90}).json()
        assert body["decisions"]
        assert "heuristic" in body["confidence_note"].lower()
        for d in body["decisions"]:
            assert 0 < d["confidence"] <= 100
            assert d["confidence_basis"] == "heuristic"
            assert d["evidence"]
            assert d["expected_impact"]["basis"]

    def test_confidence_breakdown_sums_to_score(self, client):
        for d in client.get(f"{PREFIX}/decisions").json()["decisions"]:
            total = sum(c["points"] for c in d["confidence_breakdown"])
            assert abs(total - d["confidence"]) <= 5  # clamped at the bounds


class TestAssistant:
    @pytest.mark.parametrize(
        "question,intent",
        [
            ("Why is revenue changing?", "revenue_change"),
            ("Which region is performing best?", "best_performer"),
            ("Show me unusual behaviour.", "anomaly"),
            ("What is the 30 day forecast?", "forecast"),
            ("Tell me about my customers", "customer"),
            ("What should I do next?", "action"),
        ],
    )
    def test_intent_routing(self, client, question, intent):
        r = client.post(f"{PREFIX}/assistant/ask", json={"question": question, "window": 90})
        assert r.status_code == 200
        assert r.json()["intent"] == intent

    def test_answers_are_grounded_in_numbers(self, client):
        body = client.post(
            f"{PREFIX}/assistant/ask", json={"question": "Why is revenue changing?", "window": 90}
        ).json()
        assert "$" in body["answer"] or "%" in body["answer"]
        assert body["evidence"]
        assert body["action"]

    @pytest.mark.parametrize(
        "question,intent",
        [
            # Singular and plural must route identically — `\bcustomer\b` style
            # patterns silently failed on plurals before this was fixed.
            ("customer", "customer"),
            ("customers", "customer"),
            ("product", "product"),
            ("products", "product"),
            ("region", "region"),
            ("regions", "region"),
            ("forecast", "forecast"),
            ("forecasts", "forecast"),
            ("anomaly", "anomaly"),
            ("anomalies", "anomaly"),
            ("margin", "margin"),
            ("margins", "margin"),
            ("opportunity", "opportunity"),
            ("opportunities", "opportunity"),
        ],
    )
    def test_singular_and_plural_route_the_same(self, client, question, intent):
        r = client.post(f"{PREFIX}/assistant/ask", json={"question": question, "window": 90})
        assert r.status_code == 200
        assert r.json()["intent"] == intent

    def test_declines_when_data_is_unavailable(self, client):
        """The assistant must say what it cannot answer, not invent it."""
        rows = ["order_date,product_name,revenue,quantity"]
        rows += [f"2024-0{(i % 9) + 1}-15,Widget{i % 3},{100 + i},2" for i in range(150)]
        up = client.post(
            f"{PREFIX}/data/upload",
            files={"file": ("nomargin.csv", io.BytesIO("\n".join(rows).encode()), "text/csv")},
        )
        assert up.status_code == 200
        ds_id = up.json()["dataset"]["id"]
        try:
            body = client.post(
                f"{PREFIX}/assistant/ask",
                json={"question": "what are my margins?", "dataset_id": ds_id},
            ).json()
            # No cost/profit column exists, so it must decline rather than fabricate.
            assert "no cost or profit" in body["answer"].lower()
            assert not body["evidence"] or all(
                "$" not in str(e) or "margin" not in str(e).lower() for e in body["evidence"]
            )
        finally:
            client.delete(f"{PREFIX}/data/datasets/{ds_id}")
            client.post(f"{PREFIX}/data/demo")

    def test_rejects_empty_question(self, client):
        r = client.post(f"{PREFIX}/assistant/ask", json={"question": "   "})
        assert r.status_code == 422

    def test_unknown_question_still_answers_from_data(self, client):
        body = client.post(f"{PREFIX}/assistant/ask", json={"question": "purple monkey dishwasher"}).json()
        assert body["answer"]
        assert body["engine"] == "deterministic"


class TestDataEndpoints:
    def test_upload_valid_csv(self, client):
        rows = ["order_date,product_name,revenue,quantity,region"]
        rows += [f"2024-0{(i % 9) + 1}-15,Widget{i % 3},{100 + i},2,North" for i in range(150)]
        content = "\n".join(rows).encode()
        r = client.post(
            f"{PREFIX}/data/upload",
            files={"file": ("test.csv", io.BytesIO(content), "text/csv")},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["dataset"]["rows"] > 0
        assert body["report"]["quality_score"] > 0
        # Clean up so later tests are not affected by a lingering active dataset.
        client.delete(f"{PREFIX}/data/datasets/{body['dataset']['id']}")
        client.post(f"{PREFIX}/data/demo")

    def test_rejects_non_csv(self, client):
        r = client.post(
            f"{PREFIX}/data/upload",
            files={"file": ("bad.exe", io.BytesIO(b"MZ\x00binary"), "application/octet-stream")},
        )
        assert r.status_code == 415

    def test_rejects_csv_without_required_columns(self, client):
        r = client.post(
            f"{PREFIX}/data/upload",
            files={"file": ("bad.csv", io.BytesIO(b"foo,bar\n1,2\n"), "text/csv")},
        )
        assert r.status_code == 422
        assert "detail" in r.json()

    def test_rejects_empty_upload(self, client):
        r = client.post(f"{PREFIX}/data/upload", files={"file": ("empty.csv", io.BytesIO(b""), "text/csv")})
        assert r.status_code == 400

    @pytest.mark.parametrize("kind", ["summary", "orders", "insights"])
    def test_exports(self, client, kind):
        r = client.get(f"{PREFIX}/data/export", params={"kind": kind, "window": 30})
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/csv")
        assert len(r.content) > 50

    def test_rejects_unknown_export_kind(self, client):
        assert client.get(f"{PREFIX}/data/export", params={"kind": "hack"}).status_code == 422

    def test_demo_cannot_be_deleted(self, client):
        assert client.delete(f"{PREFIX}/data/datasets/demo-sales").status_code == 400

    def test_quality_reports_breakdown(self, client):
        body = client.get(f"{PREFIX}/data/quality").json()
        assert 0 <= body["quality_score"] <= 100
        assert body["schema"]


class TestModelEndpoints:
    def test_status(self, client):
        body = client.get(f"{PREFIX}/model/status").json()
        assert body["pipeline"]

    def test_metrics_train_real_models(self, client):
        body = client.get(f"{PREFIX}/model/metrics").json()
        assert body["models"]
        tasks = {m["task"] for m in body["models"]}
        assert "forecasting" in tasks
        assert "not SHAP" in body["explainability_note"] or "not shap" in body["explainability_note"].lower()

    def test_glossary_explains_metrics(self, client):
        body = client.get(f"{PREFIX}/model/metrics").json()
        assert {"f1", "mae", "rmse", "r2"} <= set(body["glossary"])


class TestErrorHandling:
    def test_unknown_api_route_returns_json_404(self, client):
        r = client.get(f"{PREFIX}/does-not-exist")
        assert r.status_code == 404
        assert r.json()["code"] == "http_404"

    def test_unknown_dataset_returns_404(self, client):
        r = client.get(f"{PREFIX}/analytics/overview", params={"dataset_id": "nope"})
        assert r.status_code == 404

    def test_errors_never_leak_tracebacks(self, client):
        r = client.get(f"{PREFIX}/analytics/overview", params={"window": -5})
        assert r.status_code == 422
        assert "Traceback" not in r.text

    def test_spa_fallback_serves_app(self, client):
        r = client.get("/some/client/route")
        assert r.status_code == 200
        assert "text/html" in r.headers["content-type"]


def test_openapi_schema_is_valid(client):
    schema = client.get("/api/openapi.json").json()
    assert schema["info"]["title"]
    assert len(schema["paths"]) > 15
