# syntax=docker/dockerfile:1
# QueryPilot in one image: the API, the dashboard and the embeddable widget on one port, data in /data.
#
#   docker build -t querypilot .
#   docker run -d --name querypilot -p 8000:8000 -v querypilot-data:/data querypilot
#
# Open http://localhost:8000 and sign in with the admin key printed by `docker logs querypilot`.
# For the AI model too, use `docker compose up -d` (docker-compose.yml) instead.

# 1. Dashboard and widget as static files. They are the same on every CPU, so build them once, natively.
FROM --platform=$BUILDPLATFORM node:22-alpine AS dashboard
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# An empty API address makes the dashboard call the server it was loaded from.
ENV NEXT_OUTPUT=export NEXT_PUBLIC_API_URL="" NEXT_TELEMETRY_DISABLED=1
RUN npm run build

# 2. The API, serving the files above.
FROM python:3.12-slim
ARG VERSION=1.0.0
LABEL org.opencontainers.image.title="QueryPilot" \
      org.opencontainers.image.description="Self-hosted AI search and reports for your application, with an embeddable widget" \
      org.opencontainers.image.source="https://github.com/sajidur/AiPlugin" \
      org.opencontainers.image.version="${VERSION}"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_ROOT_USER_ACTION=ignore
# unixodbc is the ODBC library pyodbc loads. SQL Server sources also need Microsoft's ODBC driver.
RUN apt-get update && apt-get install -y --no-install-recommends unixodbc && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY backend/requirements.txt .
RUN pip install -r requirements.txt
COPY backend/app ./app
COPY --from=dashboard /src/out ./static
RUN useradd --create-home --uid 10001 querypilot && mkdir -p /data && chown querypilot /data

# Safe defaults for a single machine. Override any of them with -e NAME=value.
# Secrets (JWT_SECRET, ADMIN_API_KEY, CREDENTIAL_ENCRYPTION_KEY) are created on first start in
# /data/secrets.env unless you pass them in. BACKEND_CORS_ORIGINS must list the sites that embed the widget.
ENV APP_ENV=production \
    PORT=8000 \
    WEB_CONCURRENCY=1 \
    DATABASE_URL=sqlite:////data/querypilot.db \
    QUERYPILOT_DATA=/data \
    QUERYPILOT_SECRETS_FILE=/data/secrets.env \
    STATIC_DIR=/app/static \
    BACKEND_CORS_ORIGINS=http://localhost:8000,http://127.0.0.1:8000 \
    OLLAMA_BASE_URL=http://host.docker.internal:11434

USER querypilot
VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/ready' % os.environ.get('PORT', '8000'), timeout=4)"]
CMD ["python", "-m", "app.bootstrap"]
