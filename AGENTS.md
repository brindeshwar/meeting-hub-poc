# AGENTS.md: Meeting Hub POC

Instructions for **any** coding agent (Claude Code, Codex, Cursor, Copilot, Gemini CLI, Aider, …) and
for humans. This file is the source of truth for working in this repo. Each service has its own
`AGENTS.md` with the rules for that service; tool-specific files (`CLAUDE.md`) only add to them.

## 1. What this repo is

One repo, three services that each run on their own, plus a small shared package:

```
Slack ──► services/slack ──MCP──► services/hub ──► Postgres + pgvector (Neon) | in-memory
          (Slack agent)           (MCP server)  └──HTTP POST /tasks──► services/jira ──► Jira Cloud
Streamlit / any MCP client ──MCP──┘
```

| Folder | Package | What it is |
|---|---|---|
| `services/hub` | `meeting-hub` (`meeting_hub`) | MCP server: stores transcripts, extracts insights, answers questions with hybrid search, sends action items to Jira |
| `services/slack` | `slack-bot` (`slack_bot`) | Slack agent and slash commands; talks to the hub only over MCP |
| `services/jira` | `jira-task-service` (`jira_service`) | FastAPI service that creates/updates Jira tasks idempotently |
| `packages/common` | `meeting-common` (`meeting_common`) | Code every service shares (settings, LLM + tracing setup, database pool, due-date resolution) |
| `e2e` | - | Offline end-to-end test: MCP client → hub → Jira service → fake Jira Cloud |
| `evals` | - | Labelled meetings and questions, scored with the real models (`evals/README.md`) |

The services talk only through the contract in [`docs/INTEGRATION.md`](docs/INTEGRATION.md) (MCP tools,
the `/tasks` HTTP API, shared schemas). Importing one service's code from another is not allowed;
shared code goes in `packages/common`.

Read next: `docs/STATUS.md` (state, backlog, decisions, **handoff log**), `docs/ARCHITECTURE.md`
(system view), then the `AGENTS.md` and `docs/ARCHITECTURE.md` of the service you're changing.

## 2. Commands (run from the repo root)

| Task | Command |
|---|---|
| Install / update everything | `uv sync` (one `.venv` and one `uv.lock` for the whole repo) |
| Configure | `cp .env.example .env`, then fill it in (see `SETUP.md`) |
| Run everything (one command) | `uv run python scripts/run_all.py` (`--ui`, `--no-slack`, `--no-jira`; Ctrl-C stops all) |
| Run the Jira service | `uv run jira-task-service` (http://127.0.0.1:8000) |
| Run the hub | `uv run meeting-hub` (http://127.0.0.1:8001/mcp) |
| Run the Slack bot | `uv run slack-bot` |
| Streamlit UI | `uv run streamlit run services/hub/streamlit_app.py` |
| All checks (= CI) | `uv run python scripts/check.py` |
| One project's tests | `uv run pytest services/hub` (or `services/slack`, `services/jira`, `packages/common`, `e2e`) |
| Evals (real models, needs keys) | `uv run python evals/run_evals.py` |
| Live smoke test of every account | `uv run python scripts/smoke.py` |
| Live end-to-end check (services running) | `uv run python scripts/load_samples.py`, then `uv run python scripts/live_check.py` |
| Lint / format | `uv run ruff check .` / `uv run ruff format .` |
| Pre-commit | `uv run pre-commit run --all-files` |
| Everything in Docker | `docker compose up --build` (add `--profile slack` for the bot) |

Run `uv sync` at the root, not inside a service folder (there it would sync only that service).
Run pytest **once per project**: each service has its own `tests` package and fakes, so a single
`pytest` over all of them would mix them up. `scripts/check.py` does this for you.

**Definition of done:** `uv run python scripts/check.py` passes.

## 3. Rules that apply everywhere

- **Config:** each service reads settings only through its `config.Settings`. All of them read the one
  root `.env` (found by `meeting_common.settings.find_env_file`). Blank values mean "use the default".
  Names shared by several services mean the same thing everywhere (`MCP_AUTH_TOKEN`,
  `JIRA_SERVICE_API_KEY`, provider keys); names for one service carry its prefix
  (`SLACK_HOST`, `JIRA_SERVICE_PORT`).
- **Contract:** changing a tool's name/arguments/result, `ActionItem`, or the `/tasks` payload is a
  breaking change. Update `docs/INTEGRATION.md`, both sides, and `CHANGELOG.md` (marked **BREAKING**) in
  the same PR.
- **Tests:** no network. Every service has fakes for its external systems. Bug fixes include a
  regression test.
- **LLMs:** build models only through `meeting_common.llm` (`chat`, `structured`, `chat_models`), which
  handles the provider fallback and retries, and pass `meeting_common.observability.run_config(...)` to
  every chain or graph call so tracing works. Never hardcode model IDs outside the settings.
- **Errors:** never swallow errors or return fake fallback results; raise a clear error. (Falling back to
  another *provider* for the same request is fine; inventing an answer is not.)
- **Security:** never commit `.env`, tokens, keys or connection strings. `gitleaks` runs in pre-commit
  and CI. Never put secrets in docs, logs, tests or commit messages.
- **Style:** Python 3.12+, type hints, Pydantic v2 at boundaries, ruff (line length 100, one config at
  the root), `logging` not `print` (scripts excepted). Comments explain *why*.

## 4. Workflow

**`main` is protected:** every change goes through a PR with green, up-to-date CI (lint, tests on
3.12/3.13/3.14, secret scan, Docker build of each service) and is rebase-merged. Never push to `main`
directly or force-push.

- **Branches:** `feat/…`, `fix/…`, `docs/…`, `chore/…`, `refactor/…`, `ci/…`, `build/…` from `main`.
- **Commits:** [Conventional Commits](https://www.conventionalcommits.org) with the service as scope:
  `feat(hub): add list_speakers tool`, `fix(jira): …`, `feat(slack): …`, `build: …`. Each commit passes
  the checks on its own.
- **PRs:** fill in the template. User-visible changes go under `## [Unreleased]` in `CHANGELOG.md`.
- **Releases:** one version for the repo (SemVer), tagged `vX.Y.Z`. Tags from before the merge carry
  the service name (`hub-v0.3.0`, `slack-v0.3.0`, `jira-v0.3.0`).

## 5. Handoff protocol (multi-agent)

1. **Start:** read `docs/STATUS.md` (Known issues, Backlog, latest Handoff entries).
2. **During:** record decisions someone could reasonably question in its Decision log.
3. **End:** add a dated Handoff entry on top: what changed, what you verified and how, what's
   unfinished, what's next. Update Health and Backlog.
4. Be honest about verification: "tests pass" is not "verified live against the real services".

## 6. Gotchas

- **Windows:** never create a top-level folder named `MCP`/`Mcp`. The filesystem is
  case-insensitive, so ruff would treat the `mcp` package as first-party.
- The per-service `CHANGELOG.md` and `docs/STATUS.md` files are history up to v0.3.0. New entries go
  in the root files.
