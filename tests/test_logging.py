"""Tests for structured JSON operational logging and correlation ID tracking."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_structured_operational_logs_written_with_request_id(tmp_path: Path) -> None:
    log_path = tmp_path / "logs" / "service.log"
    settings = Settings(
        app_name="telemetry-rest-service",
        app_version="1.0.0",
        app_env="production",
        log_level="INFO",
        log_format="json",
        log_file=str(log_path),
        db_path=str(tmp_path / "data" / "telemetry.db"),
    )

    app = create_app(settings)
    correlation_id = "ci-trace-8472"

    with TestClient(app) as client:
        res = client.post(
            "/api/v1/events",
            headers={"X-Request-ID": correlation_id},
            json={"service_name": "ci-check", "event_type": "smoke", "status": "ok"},
        )
        assert res.status_code == 201
        assert res.headers["X-Request-ID"] == correlation_id
        assert float(res.headers["X-Process-Time-Ms"]) >= 0.0

    assert log_path.exists()
    raw_lines = [line for line in log_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    parsed_logs = [json.loads(line) for line in raw_lines]

    events = [entry.get("event") for entry in parsed_logs]
    assert "app_startup" in events
    assert "telemetry_event_created" in events
    assert "http_request_completed" in events
    assert "app_shutdown" in events

    correlated = [entry for entry in parsed_logs if entry.get("request_id") == correlation_id]
    assert len(correlated) >= 2

    http_log = next(entry for entry in correlated if entry.get("event") == "http_request_completed")
    assert http_log["method"] == "POST"
    assert http_log["path"] == "/api/v1/events"
    assert http_log["status_code"] == 201
    assert isinstance(http_log["duration_ms"], float)
    assert http_log["service"] == "telemetry-rest-service"
    assert http_log["environment"] == "production"
