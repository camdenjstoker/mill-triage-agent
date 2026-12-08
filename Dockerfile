# One image: build the React app, then run FastAPI, which serves both the API
# and the built frontend. Railway builds this (railway.json); locally:
#   docker build -t mill-triage . && docker run -p 8000:8000 --env-file .env -e DEMO_PASSCODE=pick-one mill-triage

# --- 1. Frontend -----------------------------------------------------------------
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

# --- 2. Backend ------------------------------------------------------------------
FROM python:3.14-slim
COPY --from=ghcr.io/astral-sh/uv:0.12 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH"
WORKDIR /app

# Dependencies first, so code changes don't reinstall them.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY src/ src/
RUN uv sync --locked --no-dev

# What the app reads at runtime: seed CSVs, skills, scorecard results.
COPY data/*.csv data/
COPY skills/ skills/
COPY evals/results/ evals/results/
COPY --from=web /web/dist web/dist

# The demo must never run open: startup fails without DEMO_PASSCODE.
# Data lives on the Railway volume (RAILWAY_VOLUME_MOUNT_PATH); Railway mounts
# volumes as root, so the container runs as root too.
ENV REQUIRE_DEMO_PASSCODE=1 PORT=8000
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn triage.api:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*'"]
