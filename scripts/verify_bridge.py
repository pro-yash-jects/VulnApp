"""Bridge-network container verification script executed inside Docker Compose."""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any


def request_json(
    url: str,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, Any] | None]:
    """Perform an HTTP request using Python stdlib and decode any JSON body."""
    body_bytes = json.dumps(payload).encode("utf-8") if payload is not None else None
    req_headers = {"Content-Type": "application/json", **(headers or {})}
    req = urllib.request.Request(url, data=body_bytes, headers=req_headers, method=method)

    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        return exc.code, json.loads(raw) if raw else None


def main() -> int:
    """Verify service health, CRUD persistence, and telemetry across bridge network."""
    target = os.getenv("TARGET_URL", "http://api:8000").rstrip("/")
    request_id = "bridge-verify-001"

    status_code, health = request_json(f"{target}/health")
    if status_code != 200 or not health or health.get("status") != "healthy":
        print(json.dumps({"check": "health", "passed": False, "status_code": status_code}))
        return 1

    status_code, created = request_json(
        f"{target}/api/v1/events",
        method="POST",
        headers={"X-Request-ID": request_id},
        payload={
            "service_name": "bridge-verifier",
            "event_type": "deployment_check",
            "status": "ok",
            "latency_ms": 11.4,
            "metadata": {"network": "isolated-bridge"},
        },
    )
    if status_code != 201 or not created:
        print(json.dumps({"check": "create_event", "passed": False, "status_code": status_code}))
        return 1

    event_id = created["id"]

    status_code, telemetry = request_json(f"{target}/telemetry")
    if status_code != 200 or not telemetry or telemetry["persisted"]["total_events"] < 1:
        print(json.dumps({"check": "telemetry", "passed": False, "status_code": status_code}))
        return 1

    status_code, _ = request_json(f"{target}/api/v1/events/{event_id}", method="DELETE")
    if status_code != 204:
        print(json.dumps({"check": "delete_event", "passed": False, "status_code": status_code}))
        return 1

    print(
        json.dumps(
            {
                "check": "bridge_verification",
                "passed": True,
                "target": target,
                "request_id": request_id,
                "runtime_requests": telemetry["runtime"]["total_requests"],
            }
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
