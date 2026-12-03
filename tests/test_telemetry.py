"""Tests for runtime telemetry aggregation and volume-backed persistence."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_telemetry_snapshot_tracks_requests_and_persisted_events(client: TestClient) -> None:
    client.post(
        "/api/v1/events",
        json={"service_name": "ingest", "event_type": "batch", "status": "ok", "latency_ms": 40.0},
    )
    client.post(
        "/api/v1/events",
        json={
            "service_name": "ingest",
            "event_type": "batch",
            "status": "error",
            "latency_ms": 120.0,
        },
    )
    client.get("/health/live")

    res = client.get("/telemetry")
    assert res.status_code == 200
    body = res.json()

    assert body["runtime"]["total_requests"] >= 3
    assert body["runtime"]["p95_latency_ms"] >= body["runtime"]["p50_latency_ms"] >= 0.0
    assert "201" in body["runtime"]["requests_by_status"]
    assert body["persisted"]["total_events"] == 2
    assert body["persisted"]["avg_event_latency_ms"] == 80.0
    assert body["persisted"]["max_event_latency_ms"] == 120.0
    assert body["persisted"]["events_by_status"] == {"ok": 1, "error": 1}
    assert body["persisted"]["events_by_service"] == {"ingest": 2}


def test_events_persist_across_application_restarts(tmp_path: Path) -> None:
    settings = Settings(
        app_env="production",
        log_file=str(tmp_path / "logs" / "service.log"),
        db_path=str(tmp_path / "data" / "telemetry.db"),
    )

    app_instance_1 = create_app(settings)
    with TestClient(app_instance_1) as client_1:
        create_res = client_1.post(
            "/api/v1/events",
            json={
                "service_name": "edge-gateway",
                "event_type": "startup_probe",
                "status": "ok",
                "latency_ms": 15.2,
                "metadata": {"persisted": True},
            },
        )
        assert create_res.status_code == 201
        created_id = create_res.json()["id"]

    # Simulate container/process restart reusing the same persistent database path
    app_instance_2 = create_app(settings)
    with TestClient(app_instance_2) as client_2:
        fetch_res = client_2.get(f"/api/v1/events/{created_id}")
        assert fetch_res.status_code == 200
        assert fetch_res.json()["service_name"] == "edge-gateway"
        assert fetch_res.json()["metadata"] == {"persisted": True}
