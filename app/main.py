"""FastAPI REST API & Operational Telemetry service."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Query, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware

from app.config import Settings, get_settings
from app.logging_config import configure_logging, reset_request_id, set_request_id
from app.schemas import (
    HealthResponse,
    LoggingHealth,
    PersistedTelemetrySummary,
    ProbeResponse,
    RuntimeTelemetry,
    ServiceInfoResponse,
    StorageHealth,
    TelemetryEventCreate,
    TelemetryEventListResponse,
    TelemetryEventResponse,
    TelemetrySnapshotResponse,
)
from app.storage import TelemetryStore
from app.telemetry import TelemetryRegistry


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure a FastAPI REST & Telemetry application instance."""
    cfg = settings or get_settings()
    logger, file_logging_enabled = configure_logging(cfg, enable_file=False)
    store = TelemetryStore(cfg.db_path)
    registry = TelemetryRegistry()

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI) -> AsyncIterator[None]:
        configured_logger, file_enabled = configure_logging(cfg, enable_file=True)
        app_instance.state.logger = configured_logger
        app_instance.state.file_logging_enabled = file_enabled
        store.init_db()
        configured_logger.info(
            "Service startup completed and persistent storage initialized",
            extra={
                "event": "app_startup",
                "db_path": cfg.db_path,
                "log_file": cfg.log_file,
            },
        )
        try:
            yield
        finally:
            snap = registry.snapshot()
            configured_logger.info(
                "Service shutdown completed gracefully",
                extra={
                    "event": "app_shutdown",
                    "uptime_seconds": snap["uptime_seconds"],
                    "total_requests": snap["total_requests"],
                },
            )

    application = FastAPI(
        title=cfg.app_name,
        version=cfg.app_version,
        description=(
            "Containerized Python REST & Telemetry service with structured operational logging, "
            "isolated bridge networking, and persistent storage."
        ),
        lifespan=lifespan,
    )

    application.state.settings = cfg
    application.state.logger = logger
    application.state.store = store
    application.state.registry = registry
    application.state.file_logging_enabled = file_logging_enabled

    if cfg.cors_origins.strip():
        origins = [item.strip() for item in cfg.cors_origins.split(",") if item.strip()]
        application.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=False,
            allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
            allow_headers=["Content-Type", "X-Request-ID"],
        )

    @application.middleware("http")
    async def operational_telemetry_middleware(request: Request, call_next) -> Response:
        request_id = request.headers.get("X-Request-ID") or str(uuid4())
        token = set_request_id(request_id)
        registry.request_started()
        start = time.perf_counter()
        status_code = status.HTTP_500_INTERNAL_SERVER_ERROR

        try:
            response = await call_next(request)
            status_code = response.status_code
        except Exception as exc:
            duration_ms = round((time.perf_counter() - start) * 1000.0, 3)
            registry.request_finished(request.url.path, status_code, duration_ms)
            logger.exception(
                "Unhandled exception processing HTTP request",
                extra={
                    "event": "http_request_failed",
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": status_code,
                    "duration_ms": duration_ms,
                    "client_ip": request.client.host if request.client else "unknown",
                    "error": str(exc),
                },
            )
            reset_request_id(token)
            raise

        duration_ms = round((time.perf_counter() - start) * 1000.0, 3)
        route = request.scope.get("route")
        route_path = route.path if route else request.url.path
        registry.request_finished(route_path, status_code, duration_ms)

        response.headers["X-Request-ID"] = request_id
        response.headers["X-Process-Time-Ms"] = str(duration_ms)

        log_level = (
            logger.error
            if status_code >= 500
            else logger.warning
            if status_code >= 400
            else logger.info
        )
        log_level(
            f"{request.method} {request.url.path} completed with {status_code}",
            extra={
                "event": "http_request_completed",
                "method": request.method,
                "path": request.url.path,
                "status_code": status_code,
                "duration_ms": duration_ms,
                "client_ip": request.client.host if request.client else "unknown",
            },
        )
        reset_request_id(token)
        return response

    @application.get("/", response_model=ServiceInfoResponse, tags=["Service"])
    async def service_root() -> ServiceInfoResponse:
        """Expose service identity and endpoint discovery."""
        return ServiceInfoResponse(
            service=cfg.app_name,
            version=cfg.app_version,
            environment=cfg.app_env,
            endpoints={
                "health": "/health",
                "liveness": "/health/live",
                "readiness": "/health/ready",
                "telemetry": "/telemetry",
                "events": "/api/v1/events",
                "docs": "/docs",
            },
        )

    @application.get("/health", response_model=HealthResponse, tags=["Health"])
    async def health_check(response: Response) -> HealthResponse:
        """Return detailed service, persistent storage, and logging health status."""
        storage_status = store.check_health()
        is_healthy = storage_status["status"] == "connected"
        if not is_healthy:
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

        return HealthResponse(
            status="healthy" if is_healthy else "degraded",
            timestamp=datetime.now(UTC).isoformat(),
            service=cfg.app_name,
            version=cfg.app_version,
            environment=cfg.app_env,
            uptime_seconds=registry.uptime_seconds(),
            storage=StorageHealth(**storage_status),
            logging=LoggingHealth(
                format=cfg.log_format,
                level=cfg.log_level,
                file_enabled=application.state.file_logging_enabled,
                log_file=cfg.log_file,
            ),
        )

    @application.get("/health/live", response_model=ProbeResponse, tags=["Health"])
    async def liveness_probe() -> ProbeResponse:
        """Container liveness probe."""
        return ProbeResponse(status="alive")

    @application.get("/health/ready", response_model=ProbeResponse, tags=["Health"])
    async def readiness_probe(response: Response) -> ProbeResponse:
        """Container readiness probe verifying persistent volume DB connectivity."""
        storage_status = store.check_health()
        if storage_status["status"] != "connected":
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
            return ProbeResponse(status="not_ready", detail=storage_status["error"])
        return ProbeResponse(status="ready")

    @application.get("/telemetry", response_model=TelemetrySnapshotResponse, tags=["Telemetry"])
    async def get_telemetry_snapshot() -> TelemetrySnapshotResponse:
        """Return real-time operational telemetry and persisted event aggregates."""
        return TelemetrySnapshotResponse(
            service=cfg.app_name,
            version=cfg.app_version,
            environment=cfg.app_env,
            timestamp=datetime.now(UTC).isoformat(),
            runtime=RuntimeTelemetry(**registry.snapshot()),
            persisted=PersistedTelemetrySummary(**store.get_summary()),
        )

    @application.post(
        "/api/v1/events",
        response_model=TelemetryEventResponse,
        status_code=status.HTTP_201_CREATED,
        tags=["Events"],
    )
    async def create_telemetry_event(payload: TelemetryEventCreate) -> TelemetryEventResponse:
        """Ingest and persist a structured operational telemetry event."""
        record = store.create_event(payload)
        logger.info(
            "Persisted telemetry event",
            extra={
                "event": "telemetry_event_created",
                "event_id": record.id,
                "service_name": record.service_name,
                "event_type": record.event_type,
                "event_status": record.status,
            },
        )
        return record

    @application.get("/api/v1/events", response_model=TelemetryEventListResponse, tags=["Events"])
    async def list_telemetry_events(
        service_name: str | None = Query(default=None),
        event_status: Literal["ok", "degraded", "error"] | None = Query(
            default=None, alias="status"
        ),
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> TelemetryEventListResponse:
        """Query persisted telemetry events from storage volume."""
        items, total = store.list_events(
            service_name=service_name,
            status=event_status,
            limit=limit,
            offset=offset,
        )
        return TelemetryEventListResponse(total=total, limit=limit, offset=offset, items=items)

    @application.get(
        "/api/v1/events/{event_id}",
        response_model=TelemetryEventResponse,
        tags=["Events"],
    )
    async def get_telemetry_event(event_id: str) -> TelemetryEventResponse:
        """Fetch a single telemetry event by ID."""
        record = store.get_event(event_id)
        if record is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Telemetry event '{event_id}' not found",
            )
        return record

    @application.delete(
        "/api/v1/events/{event_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        tags=["Events"],
    )
    async def delete_telemetry_event(event_id: str) -> Response:
        """Delete a telemetry event by ID from persistent storage."""
        deleted = store.delete_event(event_id)
        if not deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Telemetry event '{event_id}' not found",
            )
        logger.info(
            "Deleted telemetry event",
            extra={"event": "telemetry_event_deleted", "event_id": event_id},
        )
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return application


app = create_app()
