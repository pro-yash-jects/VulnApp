# ==============================================================================
# Multi-Stage Hardened Dockerfile for Python REST API & Telemetry Service
# ==============================================================================

# Stage 1: Dependency Builder
FROM python:3.12-alpine AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /build

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Stage 2: Minimal Non-Root Production Runtime
FROM python:3.12-alpine AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    APP_HOST=0.0.0.0 \
    APP_PORT=8000 \
    DB_PATH=/app/data/telemetry.db \
    LOG_FILE=/app/logs/service.log

WORKDIR /app

# Apply OS security patches, remove unused package managers from runtime, and create non-root user
RUN apk update && \
    apk upgrade --no-cache && \
    rm -rf /var/cache/apk/* /usr/local/lib/python3.12/site-packages/pip* /usr/local/lib/python3.12/ensurepip && \
    addgroup -g 10001 -S appuser && \
    adduser -u 10001 -S -G appuser -s /sbin/nologin -h /home/appuser appuser && \
    mkdir -p /app/data /app/logs && \
    chown -R 10001:10001 /app

# Copy isolated virtual environment (without pip/setuptools) and application source
COPY --from=builder --chown=10001:10001 /opt/venv /opt/venv
RUN rm -rf /opt/venv/lib/python3.12/site-packages/pip*
COPY --chown=10001:10001 app/ ./app/
COPY --chown=10001:10001 scripts/verify_bridge.py ./scripts/verify_bridge.py

USER 10001:10001

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=3)"]

CMD ["sh", "-c", "exec uvicorn app.main:app --host \"${APP_HOST}\" --port \"${APP_PORT}\" --no-access-log"]
