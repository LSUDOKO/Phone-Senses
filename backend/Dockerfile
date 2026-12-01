# Phone Senses backend: FastAPI + Tesseract (English and Hindi). Render builds this from render.yaml; it also runs
# on any Docker host (MOVE_TO_PAID.md). Migrations run on every start (backend/db.py: connect).
# Build from the repository root: docker build -f backend/Dockerfile .   (the root Dockerfile is the mock helper image)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng tesseract-ocr-hin \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
# Dependencies from the root pyproject's "backend" and "postgres" dependency groups (pip >= 25.1 reads them),
# then the code in the same layout as the repository: backend/ next to plugin/kinward_core/.
COPY pyproject.toml ./
RUN pip install -q "pip>=25.1,<27" && pip install --group backend --group postgres \
    && useradd --create-home --uid 10001 app
COPY plugin/kinward_core plugin/kinward_core
COPY backend backend

USER app
# Render sets PORT (10000 by default); elsewhere PORT defaults to 10000 too. --proxy-headers: behind Render's proxy
# (or Caddy, MOVE_TO_PAID.md) the client address comes from X-Forwarded-For, so sign-in throttling counts per client.
# Only the proxy can reach the container, so the header can be trusted here.
EXPOSE 10000
CMD ["sh", "-c", "exec uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-10000} --proxy-headers --forwarded-allow-ips='*'"]
