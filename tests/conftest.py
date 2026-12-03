"""Shared pytest fixtures with isolated temporary storage and structured log paths."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture()
def test_settings(tmp_path: Path) -> Settings:
    """Provide isolated reproducible settings backed by pytest tmp_path."""
    return Settings(
        app_name="telemetry-rest-service",
        app_version="1.0.0-test",
        app_env="development",
        log_level="INFO",
        log_format="json",
        log_file=str(tmp_path / "logs" / "service.log"),
        db_path=str(tmp_path / "data" / "telemetry.db"),
    )


@pytest.fixture()
def client(test_settings: Settings) -> Iterator[TestClient]:
    """Provide a FastAPI TestClient with active lifespan startup/shutdown hooks."""
    app = create_app(test_settings)
    with TestClient(app) as test_client:
        yield test_client
