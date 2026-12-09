# syntax=docker/dockerfile:1
# Build from the repo root:  docker build -f services/hub/Dockerfile .
FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    MCP_HOST=0.0.0.0 \
    MCP_PORT=8001

WORKDIR /app

# Workspace metadata first, so dependency layers are cached across source changes.
COPY pyproject.toml uv.lock ./
COPY packages/common/pyproject.toml packages/common/
COPY services/hub/pyproject.toml services/hub/README.md services/hub/
COPY services/slack/pyproject.toml services/slack/README.md services/slack/
COPY services/jira/pyproject.toml services/jira/README.md services/jira/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --package meeting-hub --no-install-workspace

COPY packages/common/src packages/common/src
COPY services/hub/src services/hub/src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --package meeting-hub --no-editable

# Scripts and the Streamlit page run from the hub folder, as in a local checkout.
COPY services/hub/scripts services/hub/scripts
COPY services/hub/streamlit_app.py services/hub/

RUN useradd --create-home --uid 1000 app && chown -R app /app
USER app
ENV PATH="/app/.venv/bin:$PATH"
WORKDIR /app/services/hub

EXPOSE 8001 8501
CMD ["meeting-hub"]
