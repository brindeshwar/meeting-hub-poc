# syntax=docker/dockerfile:1
# Build from the repo root:  docker build -f services/jira/Dockerfile .
FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    JIRA_SERVICE_HOST=0.0.0.0 \
    JIRA_SERVICE_PORT=8000

WORKDIR /app

# Workspace metadata first, so dependency layers are cached across source changes.
COPY pyproject.toml uv.lock ./
COPY packages/common/pyproject.toml packages/common/
COPY services/hub/pyproject.toml services/hub/README.md services/hub/
COPY services/slack/pyproject.toml services/slack/README.md services/slack/
COPY services/jira/pyproject.toml services/jira/README.md services/jira/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --package jira-task-service --no-install-workspace

COPY packages/common/src packages/common/src
COPY services/jira/src services/jira/src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --package jira-task-service --no-editable

RUN useradd --create-home --uid 1000 app && chown -R app /app
USER app
ENV PATH="/app/.venv/bin:$PATH"

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"
CMD ["jira-task-service"]
