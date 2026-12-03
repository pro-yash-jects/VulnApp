"""Thread-safe in-memory operational telemetry collector."""

from __future__ import annotations

import math
import threading
import time
from collections import Counter, deque
from datetime import UTC, datetime
from typing import Any


def _percentile(sorted_samples: list[float], pct: float) -> float:
    """Calculate percentile from pre-sorted latency samples using nearest-rank."""
    if not sorted_samples:
        return 0.0
    index = max(0, min(len(sorted_samples) - 1, math.ceil((pct / 100.0) * len(sorted_samples)) - 1))
    return round(sorted_samples[index], 3)


class TelemetryRegistry:
    """Captures request counts, error rates, and latency distributions in memory."""

    def __init__(self, max_samples: int = 1000) -> None:
        self._lock = threading.Lock()
        self._started_monotonic = time.monotonic()
        self.started_at = datetime.now(UTC).isoformat()
        self._total_requests = 0
        self._error_requests = 0
        self._active_requests = 0
        self._status_counts: Counter[str] = Counter()
        self._route_counts: Counter[str] = Counter()
        self._latencies_ms: deque[float] = deque(maxlen=max_samples)

    def request_started(self) -> None:
        """Increment active in-flight request counter."""
        with self._lock:
            self._active_requests += 1

    def request_finished(self, route: str, status_code: int, duration_ms: float) -> None:
        """Record completed request status and latency."""
        with self._lock:
            self._active_requests = max(0, self._active_requests - 1)
            self._total_requests += 1
            if status_code >= 500:
                self._error_requests += 1
            self._status_counts[str(status_code)] += 1
            self._route_counts[route] += 1
            self._latencies_ms.append(duration_ms)

    def uptime_seconds(self) -> float:
        """Return service uptime in seconds."""
        return round(time.monotonic() - self._started_monotonic, 2)

    def snapshot(self) -> dict[str, Any]:
        """Return a consistent point-in-time operational telemetry snapshot."""
        with self._lock:
            samples = sorted(self._latencies_ms)
            total = self._total_requests
            errors = self._error_requests
            avg_latency = round(sum(samples) / len(samples), 3) if samples else 0.0
            error_rate = round((errors / total) * 100.0, 2) if total > 0 else 0.0

            return {
                "started_at": self.started_at,
                "uptime_seconds": self.uptime_seconds(),
                "total_requests": total,
                "error_requests": errors,
                "error_rate_percent": error_rate,
                "active_requests": self._active_requests,
                "avg_latency_ms": avg_latency,
                "p50_latency_ms": _percentile(samples, 50),
                "p95_latency_ms": _percentile(samples, 95),
                "p99_latency_ms": _percentile(samples, 99),
                "requests_by_status": dict(self._status_counts),
                "requests_by_route": dict(self._route_counts),
            }
