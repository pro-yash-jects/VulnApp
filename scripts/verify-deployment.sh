#!/usr/bin/env bash
# ==============================================================================
# Deployment & Runtime Security Verification Script
# Validates Docker Compose config, isolated bridge networking, persistent volumes
# across container restarts, structured JSON operational logging, and container
# runtime security controls (non-root user, read-only rootfs, no-new-privileges).
# ==============================================================================
set -euo pipefail

ENV_FILE="${1:-.env.example}"
CLEANUP_ON_EXIT="${CLEANUP_ON_EXIT:-true}"

set -a
# shellcheck disable=SC1090
source "$ENV_FILE"
set +a

HOST_PORT="${HOST_PORT:-8000}"
BRIDGE_NETWORK_NAME="${BRIDGE_NETWORK_NAME:-telemetry-isolated-bridge}"
API_URL="http://127.0.0.1:${HOST_PORT}"

cleanup() {
    if [ "$CLEANUP_ON_EXIT" = "true" ]; then
        echo "[INFO] Cleaning up Docker Compose stack and volumes..."
        docker compose --env-file "$ENV_FILE" --profile verify down -v --remove-orphans >/dev/null 2>&1 || true
    fi
}
trap cleanup EXIT

echo "========================================================"
echo "Validating Compose configuration ($ENV_FILE)..."
echo "========================================================"
docker compose --env-file "$ENV_FILE" config -q

echo "[1/6] Building and starting containerized REST service..."
docker compose --env-file "$ENV_FILE" up -d --build

echo "[2/6] Waiting for container healthcheck..."
for i in $(seq 1 20); do
    if python3 -c "import urllib.request; urllib.request.urlopen('${API_URL}/health/ready', timeout=2)" >/dev/null 2>&1; then
        echo "Container ready after check #${i}"
        break
    fi
    if [ "$i" -eq 20 ]; then
        echo "ERROR: Service failed to become ready within timeout"
        docker compose --env-file "$ENV_FILE" logs api
        exit 1
    fi
    sleep 1
done

echo "[3/6] Verifying isolated bridge network (${BRIDGE_NETWORK_NAME})..."
docker network inspect "$BRIDGE_NETWORK_NAME" --format '{{.Driver}}' | grep -qx "bridge"
docker compose --env-file "$ENV_FILE" --profile verify run --rm verifier

echo "[4/6] Verifying persistent storage volume across container restart..."
EVENT_ID=$(python3 - <<PY
import json, urllib.request
req = urllib.request.Request(
    "${API_URL}/api/v1/events",
    data=json.dumps({
        "service_name": "persistence-probe",
        "event_type": "volume_check",
        "status": "ok",
        "latency_ms": 9.5,
        "metadata": {"volume": "telemetry_data"}
    }).encode(),
    headers={"Content-Type": "application/json", "X-Request-ID": "persist-check-001"},
    method="POST",
)
with urllib.request.urlopen(req, timeout=5) as resp:
    assert resp.status == 201
    print(json.loads(resp.read().decode())["id"])
PY
)

docker compose --env-file "$ENV_FILE" restart api >/dev/null
for i in $(seq 1 20); do
    if python3 -c "import urllib.request; urllib.request.urlopen('${API_URL}/health/ready', timeout=2)" >/dev/null 2>&1; then
        break
    fi
    sleep 1
done

python3 - <<PY
import json, urllib.request
with urllib.request.urlopen("${API_URL}/api/v1/events/${EVENT_ID}", timeout=5) as resp:
    assert resp.status == 200
    data = json.loads(resp.read().decode())
    assert data["service_name"] == "persistence-probe"
req = urllib.request.Request("${API_URL}/api/v1/events/${EVENT_ID}", method="DELETE")
with urllib.request.urlopen(req, timeout=5) as resp:
    assert resp.status == 204
print("Persistent volume verification PASSED for event ${EVENT_ID}")
PY

echo "[5/6] Verifying structured JSON operational logs in container volume..."
docker compose --env-file "$ENV_FILE" exec -T api python - <<'PY'
import json
from pathlib import Path

log_file = Path("/app/logs/service.log")
assert log_file.exists(), "Persistent log file /app/logs/service.log not found"
lines = [line for line in log_file.read_text(encoding="utf-8").splitlines() if line.strip()]
assert len(lines) >= 3, f"Expected >= 3 log lines, found {len(lines)}"

parsed = [json.loads(line) for line in lines]
events = {entry.get("event") for entry in parsed}
required_events = {"app_startup", "app_shutdown", "http_request_completed", "telemetry_event_created"}
missing = required_events - events
assert not missing, f"Missing expected structured log events: {missing}"

sample_http = next(e for e in parsed if e.get("event") == "http_request_completed")
for key in ("timestamp", "level", "service", "environment", "request_id", "method", "path", "status_code", "duration_ms"):
    assert key in sample_http, f"Missing key {key} in structured HTTP log"

print(f"Verified {len(parsed)} structured JSON log records (events={sorted(events)})")
PY

echo "[6/6] Verifying container runtime security hardening..."
docker compose --env-file "$ENV_FILE" exec -T api sh -c '
  UID_VAL=$(id -u)
  if [ "$UID_VAL" != "10001" ]; then
    echo "ERROR: Expected non-root UID 10001, got $UID_VAL"
    exit 1
  fi
  if touch /ro-filesystem-check 2>/dev/null; then
    echo "ERROR: Root filesystem is writable!"
    exit 1
  fi
  if ! grep -q "NoNewPrivs:[[:space:]]*1" /proc/self/status; then
    echo "ERROR: no-new-privileges is not enforced!"
    exit 1
  fi
  echo "Runtime security verified: UID=$UID_VAL, read_only=true, NoNewPrivs=1"
'

echo "========================================================"
echo "Deployment & security verification PASSED!"
echo "========================================================"
