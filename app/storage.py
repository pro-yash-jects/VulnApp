"""Persistent SQLite storage repository backed by a Docker volume."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.schemas import TelemetryEventCreate, TelemetryEventResponse


class TelemetryStore:
    """Thread-safe SQLite repository for persisting operational telemetry events."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_db(self) -> None:
        """Initialize schema, WAL journal mode, and lookup indexes."""
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS telemetry_events (
                    id TEXT PRIMARY KEY,
                    service_name TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    status TEXT NOT NULL,
                    latency_ms REAL NOT NULL,
                    metadata_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_telemetry_service_status
                ON telemetry_events (service_name, status)
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_telemetry_created_at
                ON telemetry_events (created_at DESC)
                """
            )

    def check_health(self) -> dict[str, Any]:
        """Verify database read connectivity on the persistent volume."""
        try:
            with self._connect() as conn:
                row = conn.execute("SELECT COUNT(*) AS cnt FROM telemetry_events").fetchone()
            return {
                "status": "connected",
                "db_path": str(self.db_path),
                "persisted_events": int(row["cnt"]),
                "error": None,
            }
        except sqlite3.Error as exc:
            return {
                "status": "error",
                "db_path": str(self.db_path),
                "persisted_events": None,
                "error": str(exc),
            }

    @staticmethod
    def _row_to_model(row: sqlite3.Row) -> TelemetryEventResponse:
        return TelemetryEventResponse(
            id=row["id"],
            service_name=row["service_name"],
            event_type=row["event_type"],
            status=row["status"],
            latency_ms=float(row["latency_ms"]),
            metadata=json.loads(row["metadata_json"]),
            created_at=row["created_at"],
        )

    def create_event(self, payload: TelemetryEventCreate) -> TelemetryEventResponse:
        """Insert a telemetry event and return its persisted representation."""
        event_id = str(uuid4())
        created_at = datetime.now(UTC).isoformat()
        metadata_json = json.dumps(payload.metadata)

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO telemetry_events (
                    id, service_name, event_type, status, latency_ms, metadata_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    payload.service_name,
                    payload.event_type,
                    payload.status,
                    float(payload.latency_ms),
                    metadata_json,
                    created_at,
                ),
            )

        return TelemetryEventResponse(
            id=event_id,
            service_name=payload.service_name,
            event_type=payload.event_type,
            status=payload.status,
            latency_ms=float(payload.latency_ms),
            metadata=payload.metadata,
            created_at=created_at,
        )

    def get_event(self, event_id: str) -> TelemetryEventResponse | None:
        """Retrieve a single telemetry event by UUID."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM telemetry_events WHERE id = ?",
                (event_id,),
            ).fetchone()
        return self._row_to_model(row) if row is not None else None

    def list_events(
        self,
        service_name: str | None = None,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[TelemetryEventResponse], int]:
        """List persisted telemetry events with optional filtering and pagination."""
        clauses: list[str] = []
        params: list[Any] = []

        if service_name:
            clauses.append("service_name = ?")
            params.append(service_name)
        if status:
            clauses.append("status = ?")
            params.append(status)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        with self._connect() as conn:
            total_row = conn.execute(
                f"SELECT COUNT(*) AS cnt FROM telemetry_events {where_sql}",
                params,
            ).fetchone()
            rows = conn.execute(
                f"""
                SELECT * FROM telemetry_events
                {where_sql}
                ORDER BY created_at DESC
                LIMIT ? OFFSET ?
                """,
                [*params, limit, offset],
            ).fetchall()

        return [self._row_to_model(row) for row in rows], int(total_row["cnt"])

    def delete_event(self, event_id: str) -> bool:
        """Delete a telemetry event by UUID; return True if a row was removed."""
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM telemetry_events WHERE id = ?",
                (event_id,),
            )
            return cursor.rowcount > 0

    def get_summary(self) -> dict[str, Any]:
        """Aggregate persisted event metrics across statuses and services."""
        with self._connect() as conn:
            agg_row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total_events,
                    COALESCE(AVG(latency_ms), 0.0) AS avg_latency,
                    COALESCE(MAX(latency_ms), 0.0) AS max_latency
                FROM telemetry_events
                """
            ).fetchone()
            status_rows = conn.execute(
                "SELECT status, COUNT(*) AS cnt FROM telemetry_events GROUP BY status"
            ).fetchall()
            service_rows = conn.execute(
                "SELECT service_name, COUNT(*) AS cnt FROM telemetry_events GROUP BY service_name"
            ).fetchall()

        return {
            "total_events": int(agg_row["total_events"]),
            "avg_event_latency_ms": round(float(agg_row["avg_latency"]), 3),
            "max_event_latency_ms": round(float(agg_row["max_latency"]), 3),
            "events_by_status": {row["status"]: int(row["cnt"]) for row in status_rows},
            "events_by_service": {row["service_name"]: int(row["cnt"]) for row in service_rows},
        }
