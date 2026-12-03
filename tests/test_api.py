"""Tests for RESTful telemetry event CRUD endpoints and input validation."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_create_and_fetch_telemetry_event(client: TestClient) -> None:
    payload = {
        "service_name": "checkout-api",
        "event_type": "http_request",
        "status": "ok",
        "latency_ms": 24.5,
        "metadata": {"region": "us-east-1", "http_status": 200},
    }
    create_res = client.post("/api/v1/events", json=payload)
    assert create_res.status_code == 201
    created = create_res.json()
    assert created["service_name"] == "checkout-api"
    assert created["event_type"] == "http_request"
    assert created["status"] == "ok"
    assert created["latency_ms"] == 24.5
    assert created["metadata"] == {"region": "us-east-1", "http_status": 200}
    assert "id" in created
    assert "created_at" in created

    fetch_res = client.get(f"/api/v1/events/{created['id']}")
    assert fetch_res.status_code == 200
    assert fetch_res.json()["id"] == created["id"]


def test_list_events_with_filters_and_pagination(client: TestClient) -> None:
    events = [
        {"service_name": "auth-api", "event_type": "login", "status": "ok", "latency_ms": 12.0},
        {
            "service_name": "auth-api",
            "event_type": "token_refresh",
            "status": "degraded",
            "latency_ms": 180.0,
        },
        {
            "service_name": "billing-api",
            "event_type": "charge",
            "status": "error",
            "latency_ms": 95.0,
        },
    ]
    for item in events:
        res = client.post("/api/v1/events", json=item)
        assert res.status_code == 201

    all_res = client.get("/api/v1/events?limit=2&offset=0")
    assert all_res.status_code == 200
    assert all_res.json()["total"] == 3
    assert len(all_res.json()["items"]) == 2

    filtered_res = client.get("/api/v1/events?service_name=auth-api&status=degraded")
    assert filtered_res.status_code == 200
    filtered_body = filtered_res.json()
    assert filtered_body["total"] == 1
    assert filtered_body["items"][0]["event_type"] == "token_refresh"


def test_delete_event_and_404_handling(client: TestClient) -> None:
    create_res = client.post(
        "/api/v1/events",
        json={"service_name": "worker", "event_type": "job_run", "status": "ok", "latency_ms": 5.0},
    )
    event_id = create_res.json()["id"]

    delete_res = client.delete(f"/api/v1/events/{event_id}")
    assert delete_res.status_code == 204

    missing_res = client.get(f"/api/v1/events/{event_id}")
    assert missing_res.status_code == 404

    delete_missing = client.delete(f"/api/v1/events/{event_id}")
    assert delete_missing.status_code == 404


def test_validation_rejects_invalid_payloads(client: TestClient) -> None:
    invalid_status = client.post(
        "/api/v1/events",
        json={"service_name": "api", "event_type": "ping", "status": "critical"},
    )
    assert invalid_status.status_code == 422

    blank_service = client.post(
        "/api/v1/events",
        json={"service_name": "   ", "event_type": "ping", "status": "ok"},
    )
    assert blank_service.status_code == 422

    negative_latency = client.post(
        "/api/v1/events",
        json={"service_name": "api", "event_type": "ping", "latency_ms": -1.0},
    )
    assert negative_latency.status_code == 422
