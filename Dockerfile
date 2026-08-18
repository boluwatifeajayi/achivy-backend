# syntax=docker/dockerfile:1

FROM python:3.12-slim AS base
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/srv \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv

# ---- deps: its own layer so a code change does not reinstall the world ----
FROM base AS deps
RUN apt-get update && apt-get install -y --no-install-recommends \
      build-essential libpq-dev \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt ./
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --upgrade pip \
    && /opt/venv/bin/pip install -r requirements.txt

# ---- dev: tests, reload, source mounted by compose ------------------------
FROM deps AS dev
COPY requirements-dev.txt requirements.txt ./
RUN /opt/venv/bin/pip install -r requirements-dev.txt
ENV PATH="/opt/venv/bin:$PATH"
COPY . .
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080", "--reload"]

# ---- runtime: Cloud Run. No compiler, no dev deps. ------------------------
FROM base AS runtime
RUN apt-get update && apt-get install -y --no-install-recommends libpq5 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=deps /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
COPY app ./app
COPY migrations ./migrations
COPY alembic.ini ./
RUN useradd --create-home --uid 1001 achivy && chown -R achivy /srv
USER achivy
# sh -c so $PORT expands (Cloud Run injects it); exec so uvicorn is PID 1 and
# receives SIGTERM directly, which is what makes shutdown graceful.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080} --workers 1"]
