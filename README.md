# Meeting Hub POC

[![CI](https://github.com/brindeshwar/meeting-hub-poc/actions/workflows/ci.yml/badge.svg)](https://github.com/brindeshwar/meeting-hub-poc/actions/workflows/ci.yml)

Turn meeting transcripts into answers, summaries and Jira tasks, from Slack or any MCP client.

| Service | What it does |
|---|---|
| [**Meeting hub**](services/hub) | MCP server. Stores transcripts, extracts summaries, action items and user stories, answers questions with hybrid (vector + keyword) search, and sends action items to Jira. |
| [**Slack bot**](services/slack) | A Slack agent: mention it or DM it, and it picks hub tools, shows its steps as task cards and streams the answer. Also slash commands. |
| [**Jira task service**](services/jira) | Creates or updates Jira tasks from action items (or a raw transcript), without duplicates. |

```
Slack ──► Slack bot ──MCP──► Meeting hub ──► Postgres + pgvector (Neon)
Slackbot / Claude Desktop / Streamlit ──MCP──┘    └──HTTP──► Jira task service ──► Jira Cloud
```

Each service runs on its own; together they share one `.env`, one lockfile and one CI.

## Quick start

Requires [uv](https://docs.astral.sh/uv/). Full account setup (all free tiers): [`SETUP.md`](SETUP.md).

```bash
uv sync                          # one .venv for everything
cp .env.example .env             # fill in what you need
uv run jira-task-service         # http://127.0.0.1:8000
uv run meeting-hub               # http://127.0.0.1:8001/mcp
uv run slack-bot                 # Slack (Socket Mode)
uv run streamlit run services/hub/streamlit_app.py   # web UI
```

Without a database: leave `DATABASE_URL` blank (everything stays in memory). Everything in Docker: `docker compose up --build`
(add `--profile slack` for the bot).

## Develop

```bash
uv run python scripts/check.py   # format, lint, every project's tests and the e2e test (same as CI)
uv run python evals/run_evals.py # score extraction and answers with the real models (evals/README.md)
uv run python scripts/load_samples.py && uv run python scripts/live_check.py  # live check against samples/
uv run pre-commit install        # ruff, gitleaks and lockfile checks on every commit
```

Agents and contributors: start with [`AGENTS.md`](AGENTS.md), then [`docs/STATUS.md`](docs/STATUS.md).

## Docs

| Doc | What's in it |
|---|---|
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | System view, request flows, repo layout |
| [`docs/INTEGRATION.md`](docs/INTEGRATION.md) | The contract between the services (MCP tools, `/tasks` API, shared schemas) |
| [`docs/STATUS.md`](docs/STATUS.md) | Current state, backlog, decision log, handoff log |
| [`CHANGELOG.md`](CHANGELOG.md) · [`SECURITY.md`](SECURITY.md) · [`CONTRIBUTING.md`](CONTRIBUTING.md) | |

This repo merges three earlier repos (`poc_mcp`, `poc_slack`, `poc_jira`), with their history.

## License

[MIT](LICENSE)
