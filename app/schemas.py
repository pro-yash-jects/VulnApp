"""Pydantic v2 request and response schemas for REST API & telemetry endpoints."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class ServiceInfoResponse(BaseModel):
    """Service discovery response model."""

    service: str
    version: str
    environment: str
    endpoints: dict[str, str]


class ProbeResponse(BaseModel):
    """Lightweight liveness/readiness probe response."""

    status: Literal["alive", "ready", "not_ready"]
    detail: str | None = None


class StorageHealth(BaseModel):
    """Persistent storage health details."""

    status: Literal["connected", "error"]
    db_path: str
    persisted_events: int | None = None
    error: str | None = None


class LoggingHealth(BaseModel):
    """Operational logging subsystem details."""

    format: str
    level: str
    file_enabled: bool
    log_file: str


class HealthResponse(BaseModel):
    """Comprehensive service health status."""

    status: Literal["healthy", "degraded"]
    timestamp: str
    service: str
    version: str
    environment: str
    uptime_seconds: float
    storage: StorageHealth
    logging: LoggingHealth


class TelemetryEventCreate(BaseModel):
    """Payload for recording an operational telemetry event."""

    service_name: str = Field(..., min_length=1, max_length=100)
    event_type: str = Field(..., min_length=1, max_length=64)
    status: Literal["ok", "degraded", "error"] = Field(default="ok")
    latency_ms: float = Field(default=0.0, ge=0.0, le=600000.0)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("service_name", "event_type")
    @classmethod
    def strip_non_empty(cls, value: str) -> str:
        """Ensure identifiers are stripped and non-blank."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be empty or whitespace")
        return cleaned


class TelemetryEventResponse(BaseModel):
    """Persisted telemetry event representation."""

    id: str
    service_name: str
    event_type: str
    status: Literal["ok", "degraded", "error"]
    latency_ms: float
    metadata: dict[str, Any]
    created_at: str


class TelemetryEventListResponse(BaseModel):
    """Paginated list of persisted telemetry events."""

    total: int
    limit: int
    offset: int
    items: list[TelemetryEventResponse]


class RuntimeTelemetry(BaseModel):
    """In-memory operational HTTP telemetry."""

    started_at: str
    uptime_seconds: float
    total_requests: int
    error_requests: int
    error_rate_percent: float
    active_requests: int
    avg_latency_ms: float
    p50_latency_ms: float
    p95_latency_ms: float
    p99_latency_ms: float
    requests_by_status: dict[str, int]
    requests_by_route: dict[str, int]


class PersistedTelemetrySummary(BaseModel):
    """Aggregated telemetry stored on the persistent volume."""

    total_events: int
    avg_event_latency_ms: float
    max_event_latency_ms: float
    events_by_status: dict[str, int]
    events_by_service: dict[str, int]


class TelemetrySnapshotResponse(BaseModel):
    """Combined operational runtime telemetry and persistent event summary."""

    service: str
    version: str
    environment: str
    timestamp: str
    runtime: RuntimeTelemetry
    persisted: PersistedTelemetrySummary
