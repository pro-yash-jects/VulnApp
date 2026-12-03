# Containerized REST API & Telemetry Workflow

A containerized Python REST and operational telemetry service built with **FastAPI**, **Docker**, **Docker Compose**, and **GitHub Actions**.

## Key Capabilities

- **Python REST & Telemetry Service (`app/`):** FastAPI application exposing RESTful CRUD endpoints for operational telemetry events (`/api/v1/events`), live runtime latency and traffic metrics (`/telemetry`), and liveness/readiness/storage health probes (`/health`, `/health/live`, `/health/ready`).
- **Isolated Bridge Networking (`docker-compose.yml`):** Containers communicate exclusively over a dedicated Docker Compose bridge network (`telemetry_bridge`) with non-root execution, read-only root filesystems, and `no-new-privileges` hardening.
- **Persistent Storage Volumes:** Named Docker volumes persist both SQLite telemetry records (`telemetry_data` -> `/app/data/telemetry.db`) and rotating operational log files (`telemetry_logs` -> `/app/logs/service.log`) across container restarts.
- **Reproducible Environment Configurations:** Typed Pydantic configuration (`app/config.py`) paired with `.env.example`, `config/dev.env`, and `config/prod.env` profiles.
- **Structured Operational Logging (`app/logging_config.py`):** Single-line JSON logs with `request_id` correlation, `duration_ms`, HTTP method/status, and lifecycle events (`app_startup`, `app_shutdown`, `telemetry_event_created`) emitted to both `stdout` and `/app/logs/service.log`.
- **Automated GitHub Actions CI & Deployment Verification (`.github/workflows/ci.yml`):** Runs `ruff` lint/format checks, `pytest` with coverage enforcement, Docker Compose config validation across all environment profiles, bridge-network verification, persistence checks across container restarts, and structured JSON log validation.

## Repository Structure

```text
.
├── .github/workflows/ci.yml      # Automated GitHub Actions CI & verification pipeline
├── app/
│   ├── __init__.py
│   ├── config.py                 # Typed environment settings
│   ├── logging_config.py         # Structured JSON logging + correlation IDs
│   ├── main.py                   # FastAPI app, middleware & REST routes
│   ├── schemas.py                # Pydantic v2 request/response models
│   ├── storage.py                # Volume-backed SQLite telemetry store
│   └── telemetry.py              # In-memory request & latency percentile collector
├── config/
│   ├── dev.env                   # Reproducible development profile
│   └── prod.env                  # Reproducible production profile
├── scripts/
│   ├── verify_bridge.py          # Container-to-container bridge verification script
│   └── verify-deployment.sh      # End-to-end Compose, persistence & log verification
├── tests/
│   ├── conftest.py
│   ├── test_api.py
│   ├── test_health.py
│   ├── test_logging.py
│   └── test_telemetry.py
├── .dockerignore
├── .env.example
├── .gitignore
├── docker-compose.yml
├── Dockerfile
├── pyproject.toml
├── requirements.txt
└── requirements-dev.txt
```

## API Endpoints

| Method | Path | Description |
| :--- | :--- | :--- |
| `GET` | `/` | Service metadata and endpoint catalog |
| `GET` | `/health` | Detailed health check (storage volume connectivity & logging status) |
| `GET` | `/health/live` | Lightweight container liveness probe |
| `GET` | `/health/ready` | Readiness probe verifying persistent storage access |
| `GET` | `/telemetry` | Real-time runtime HTTP telemetry (RPS, error rate, P50/P95/P99) & persisted event summary |
| `POST` | `/api/v1/events` | Ingest and persist a telemetry event |
| `GET` | `/api/v1/events` | List persisted telemetry events with `service_name`, `status`, `limit`, and `offset` filters |
| `GET` | `/api/v1/events/{event_id}` | Fetch a single persisted telemetry event |
| `DELETE` | `/api/v1/events/{event_id}` | Delete a telemetry event |

## Quickstart

### 1. Run Locally with Python

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt

ruff check app tests scripts/verify_bridge.py
ruff format --check app tests scripts/verify_bridge.py
pytest --cov=app --cov-report=term-missing
```

### 2. Run with Docker Compose

Choose a reproducible environment profile (`.env.example`, `config/dev.env`, or `config/prod.env`):

```bash
docker compose --env-file .env.example up -d --build
```

Verify endpoints:

```bash
curl -s http://localhost:8000/health | python3 -m json.tool
curl -s http://localhost:8000/telemetry | python3 -m json.tool
```

### 3. Run Full Automated Deployment Verification

Runs Compose validation, container build, isolated bridge verification (`--profile verify`), volume persistence across `docker compose restart`, and JSON operational log verification:

```bash
./scripts/verify-deployment.sh .env.example
```
