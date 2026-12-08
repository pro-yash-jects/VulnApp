# Containerized REST API & Telemetry Workflow

A containerized Python REST and operational telemetry service built with **FastAPI**, **Docker**, **Docker Compose**, and **GitHub Actions** with automated security guardrails.

## Key Capabilities

- **Python REST & Telemetry Service (`app/`):** FastAPI application exposing RESTful CRUD endpoints for operational telemetry events (`/api/v1/events`), live runtime latency and traffic metrics (`/telemetry`), and liveness/readiness/storage health probes (`/health`, `/health/live`, `/health/ready`).
- **Isolated Bridge Networking (`docker-compose.yml`):** Containers communicate exclusively over a dedicated Docker Compose bridge network (`telemetry_bridge`) with non-root execution (`UID 10001`), read-only root filesystems, and `no-new-privileges` hardening.
- **Persistent Storage Volumes:** Named Docker volumes persist both SQLite telemetry records (`telemetry_data` -> `/app/data/telemetry.db`) and rotating operational log files (`telemetry_logs` -> `/app/logs/service.log`) across container restarts.
- **Reproducible Environment Configurations:** Typed Pydantic configuration (`app/config.py`) paired with `.env.example`, `config/dev.env`, and `config/prod.env` profiles.
- **Structured Operational Logging (`app/logging_config.py`):** Single-line JSON logs with `request_id` correlation, `duration_ms`, HTTP method/status, and lifecycle events (`app_startup`, `app_shutdown`, `telemetry_event_created`) emitted to both `stdout` and `/app/logs/service.log`.
- **Automated Security & CI Pipeline (`.github/workflows/ci.yml`):**
  - **Code Quality & Testing:** `ruff check`, `ruff format --check`, and `pytest` with coverage threshold enforcement (`>= 85%`).
  - **Secret Detection:** `gitleaks` scans commit history and repository files for leaked credentials.
  - **Python SAST & SCA:** `bandit` static security analysis on `app/` and `pip-audit` dependency CVE verification.
  - **Container Security & SBOM:** `hadolint` Dockerfile security linting, `trivy fs` (vuln + misconfig) and `trivy image` scanning with SARIF upload to GitHub Security, plus SPDX SBOM generation.
  - **Deployment & Runtime Hardening Verification:** Automated Compose verification validating isolated bridge networking, restart persistence, structured JSON operational logs, non-root `UID 10001`, `read_only: true`, and `NoNewPrivs=1`.

## Repository Structure

```text
.
├── .github/workflows/ci.yml      # GitHub Actions CI, security gates & verification
├── app/
│   ├── __init__.py               # Package marker and version metadata
│   ├── config.py                 # Typed environment configuration loader
│   ├── logging_config.py         # Structured JSON logging & correlation IDs
│   ├── main.py                   # FastAPI app factory, middleware & REST routes
│   ├── schemas.py                # Pydantic v2 request/response schemas
│   ├── storage.py                # Volume-backed SQLite telemetry repository
│   └── telemetry.py              # In-memory request & latency percentile collector
├── config/
│   ├── dev.env                   # Reproducible development profile
│   └── prod.env                  # Reproducible production profile
├── scripts/
│   ├── verify_bridge.py          # Container-to-container bridge verification script
│   └── verify-deployment.sh      # End-to-end Compose, persistence, log & security check
├── tests/
│   ├── conftest.py               # Isolated temp storage/log pytest fixtures
│   ├── test_api.py               # CRUD & validation tests
│   ├── test_health.py            # Health & probe tests (including 503 degradation)
│   ├── test_logging.py           # Structured JSON log & correlation ID tests
│   └── test_telemetry.py         # Telemetry metrics & restart persistence tests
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

### 1. Run Quality, Security & Unit Tests Locally

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt

ruff check app tests scripts/verify_bridge.py
ruff format --check app tests scripts/verify_bridge.py
bandit -r app -ll
pip-audit -r requirements.txt
pytest --cov=app --cov-report=term-missing
```

### 2. Run with Docker Compose & Cloudflare Tunnel

1. Create your local `.env` file from `.env.example` (`.env` is gitignored so credentials are never committed):

```bash
cp .env.example .env
```

2. Edit `.env` and replace `TUNNEL_TOKEN` with your Cloudflare Zero Trust Tunnel token:

```dotenv
TUNNEL_TOKEN=your_real_tunnel_token
```

3. Start the stack (the `api` service binds only to `127.0.0.1:8000` for local debugging, while `cloudflared` exposes it securely over the encrypted tunnel):

```bash
docker compose up -d --build
```

4. In Cloudflare Zero Trust (**Networks > Tunnels > Public Hostnames**), point your hostname to the internal Docker Compose service URL:

```text
http://api:8000
```

Verify locally via loopback:

```bash
curl -s http://127.0.0.1:8000/health | python3 -m json.tool
curl -s http://127.0.0.1:8000/telemetry | python3 -m json.tool
```

### 3. Run Full Automated Deployment & Security Verification

Validates Compose config, builds the hardened image, verifies bridge networking (`--profile verify`), confirms persistent storage across `docker compose restart`, validates JSON operational logs, and verifies container runtime security (`UID 10001`, `read_only`, `NoNewPrivs`):

```bash
./scripts/verify-deployment.sh .env.example
```
