"""Tests for service discovery and health/readiness/liveness probes."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_service_root_discovery(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    body = response.json()
    assert body["service"] == "telemetry-rest-service"
    assert body["version"] == "1.0.0-test"
    assert body["environment"] == "development"
    assert body["endpoints"]["health"] == "/health"
    assert body["endpoints"]["telemetry"] == "/telemetry"
    assert body["endpoints"]["events"] == "/api/v1/events"


def test_health_endpoint_reports_connected_storage_and_logging(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "healthy"
    assert body["storage"]["status"] == "connected"
    assert body["storage"]["persisted_events"] == 0
    assert body["logging"]["format"] == "json"
    assert body["logging"]["file_enabled"] is True


def test_liveness_and_readiness_probes(client: TestClient) -> None:
    live_res = client.get("/health/live")
    assert live_res.status_code == 200
    assert live_res.json() == {"status": "alive", "detail": None}

    ready_res = client.get("/health/ready")
    assert ready_res.status_code == 200
    assert ready_res.json() == {"status": "ready", "detail": None}


def test_health_returns_503_when_storage_fails(tmp_path: Path) -> None:
    settings = Settings(
        app_env="development",
        log_file=str(tmp_path / "logs" / "service.log"),
        db_path=str(tmp_path / "data" / "telemetry.db"),
    )
    app = create_app(settings)
    with TestClient(app) as local_client:
        # Point store to an existing directory instead of a sqlite file to simulate storage failure
        bad_dir = tmp_path / "not_a_db_file"
        bad_dir.mkdir()
        app.state.store.db_path = bad_dir

        health_res = local_client.get("/health")
        assert health_res.status_code == 503
        assert health_res.json()["status"] == "degraded"
        assert health_res.json()["storage"]["status"] == "error"

        ready_res = local_client.get("/health/ready")
        assert ready_res.status_code == 503
        assert ready_res.json()["status"] == "not_ready"
