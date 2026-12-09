# syntax=docker/dockerfile:1
# Build from the repo root:  docker build -f services/slack/Dockerfile .
FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    SLACK_HOST=0.0.0.0 \
    INSTALLATION_DIR=/data/installations

WORKDIR /app

# Workspace metadata first, so dependency layers are cached across source changes.
COPY pyproject.toml uv.lock ./
COPY packages/common/pyproject.toml packages/common/
COPY services/hub/pyproject.toml services/hub/README.md services/hub/
COPY services/slack/pyproject.toml services/slack/README.md services/slack/
COPY services/jira/pyproject.toml services/jira/README.md services/jira/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --package slack-bot --no-install-workspace

COPY packages/common/src packages/common/src
COPY services/slack/src services/slack/src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --package slack-bot --no-editable

RUN useradd --create-home --uid 1000 app \
    && mkdir -p /data/installations && chown -R app /app /data
USER app
ENV PATH="/app/.venv/bin:$PATH"
VOLUME ["/data"]

EXPOSE 3000
CMD ["slack-bot"]
