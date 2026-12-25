# syntax=docker/dockerfile:1.7
# Multi-stage production Dockerfile for SDA: Study & Discovery AI

# ── Stage 1: Build wheelhouse / venv ──────────────────────────────────────────
FROM python:3.13-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    gcc \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build
COPY requirements.txt ./

# Install core runtime deps. Optional extras (redis, brotli, opentelemetry) can be
# enabled at build time with: --build-arg INSTALL_EXTRAS=1
ARG INSTALL_EXTRAS=0
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --upgrade pip \
    && /opt/venv/bin/pip install -r requirements.txt \
    && if [ "$INSTALL_EXTRAS" = "1" ]; then \
         /opt/venv/bin/pip install redis brotli opentelemetry-api opentelemetry-sdk opentelemetry-exporter-otlp; \
       fi

# ── Stage 2: Minimal non-root runtime image ──────────────────────────────────
FROM python:3.13-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    PORT=8080

RUN groupadd --system --gid 1001 appgroup \
    && useradd --system --uid 1001 --gid appgroup --create-home appuser

WORKDIR /app

COPY --from=builder /opt/venv /opt/venv
COPY --chown=appuser:appgroup . /app

RUN mkdir -p /app/data/uploads /app/data/chroma_db /app/backups \
    && chown -R appuser:appgroup /app/data /app/backups

USER appuser

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os, urllib.request; port = os.getenv('PORT', '8080'); urllib.request.urlopen(f'http://127.0.0.1:{port}/healthz', timeout=4).read()" || exit 1

CMD ["sh", "-c", "exec uvicorn app:app --host 0.0.0.0 --port ${PORT:-8080} --proxy-headers --forwarded-allow-ips='*'"]
