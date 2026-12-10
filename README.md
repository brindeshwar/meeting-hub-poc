# Meeting Hub POC

[![CI](https://github.com/brindeshwar/meeting-hub-poc/actions/workflows/ci.yml/badge.svg)](https://github.com/brindeshwar/meeting-hub-poc/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/brindeshwar/meeting-hub-poc)](https://github.com/brindeshwar/meeting-hub-poc/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Turn meeting transcripts into searchable notes, grounded answers and Jira tasks. Use it from Slack,
from any MCP client (Claude Desktop, Slackbot) or from a small web UI. Everything runs on free tiers.

```
Slack ──► Slack bot ──MCP──► Meeting hub ──► Postgres + pgvector (Neon) | in memory
Slackbot / Claude Desktop / Streamlit ──MCP──┘    └──HTTP POST /tasks──► Jira task service ──► Jira Cloud
```

## What it does

- **Ingest a transcript.** The hub extracts a summary, action items and user stories. Each action item
  has an owner and a due date, and spoken deadlines ("by Friday", "Wednesday next week") are resolved
  to real dates in code. The hub also splits the transcript into chunks and embeds them.
- **Ask questions.** Hybrid search combines vector similarity (pgvector HNSW) with Postgres full-text
  search, merged by reciprocal rank fusion. The answer cites its sources, and when the meetings don't
  contain the answer it says so instead of guessing.
- **Send action items to Jira.** Every action item maps to exactly one ticket through a stable label,
  so re-running updates tickets instead of duplicating them. Owners are matched to Jira users. Use
  `dry_run` to preview without touching Jira.
- **Chat in Slack.** Mention or DM the bot. A LangGraph agent picks hub tools, shows each step as a task
  card and streams its answer. It remembers the thread, so follow-ups like "and when is it due?" work.
  There are also slash commands.

| Service | Package | What it is |
|---|---|---|
| [**Meeting hub**](services/hub) | `meeting_hub` | MCP server: storage, extraction, hybrid search and answers, Jira hand-off. Streamlit UI |
| [**Slack bot**](services/slack) | `slack_bot` | Bolt app with a LangChain `create_agent` over the hub's MCP tools, plus slash commands |
| [**Jira task service**](services/jira) | `jira_service` | FastAPI service that creates or updates Jira tasks idempotently; it can also extract items from a raw transcript |
| [`packages/common`](packages/common) | `meeting_common` | Shared code: settings, model factory with fallback and retries, tracing, database pool, deadline resolution |

Each service runs, tests and deploys on its own. They share one `.env`, one lockfile and one CI, and
talk to each other only through the contract in [`docs/INTEGRATION.md`](docs/INTEGRATION.md).

## Tech stack (all free)

| Piece | Choice |
|---|---|
| Agent and answers | Groq `openai/gpt-oss-120b` |
| Extraction | Groq `openai/gpt-oss-20b`, JSON-schema structured output |
| Fallback model | NVIDIA NIM `nvidia/nemotron-3-ultra-550b-a55b` (automatic, with backoff retries) |
| Embeddings | Cloudflare Workers AI `@cf/baai/bge-m3` (1024 dims) |
| Orchestration | LangChain 1.x and LangGraph: an ingest graph, an extraction graph with validate-and-retry, the Slack `create_agent` |
| Storage and memory | Neon Postgres with pgvector (meetings, chunks, and the agent's `AsyncPostgresSaver` checkpoints), or in memory |
| Protocols | MCP 2.x (Streamable HTTP, bearer auth), FastAPI, Slack Bolt (Socket Mode or HTTP with OAuth) |
| Tracing | LangSmith and/or Langfuse, each on when its keys are set |
| Tooling | uv workspace, ruff, pytest, pre-commit with gitleaks, Docker, GitHub Actions |

## Quick start

You need [uv](https://docs.astral.sh/uv/). The full account setup, every one a free tier, is in
[`SETUP.md`](SETUP.md).

```bash
git clone https://github.com/brindeshwar/meeting-hub-poc.git && cd meeting-hub-poc
uv sync                          # one .venv for everything
cp .env.example .env             # fill in the keys (see SETUP.md)

uv run python scripts/run_all.py # everything, one command; Ctrl-C stops it all
```

`run_all.py` starts the Jira service (:8000), then the hub (http://127.0.0.1:8001/mcp), then the
Slack bot, each once the previous one is up. Every output line is prefixed with the service name, and
services whose keys aren't in `.env` are skipped. Add `--ui` for the Streamlit UI, or use
`--no-slack` / `--no-jira` to leave one out.

To run a service on its own: `uv run jira-task-service`, `uv run meeting-hub`, `uv run slack-bot`, or
`uv run streamlit run services/hub/streamlit_app.py`.

- **No database?** Leave `DATABASE_URL` blank and everything stays in memory.
- **No Jira?** Leave `JIRA_SERVICE_URL` blank; the other tools still work.
- **Docker:** `docker compose up --build` runs everything. Add `--profile slack` for the bot.

### Try it with the sample meetings

[`samples/`](samples) has six synthetic meetings: sprint planning, a support review, a security retro, a
roadmap, a data pipeline sync and a design review.

```bash
uv run python scripts/load_samples.py   # ingest them through the running hub (skips ones already stored;
                                        # --replace [TITLE] re-loads them)
uv run python scripts/live_check.py     # 15 live checks: answers, Jira dry runs, Slack conversations
```

Then, in Slack:

| Ask the bot | What happens |
|---|---|
| *What did we decide in the security incident retro?* | Answer with the decisions and their source |
| *and who is writing the incident report?* → *when is it due?* | Follow-ups in the same thread use the earlier context |
| *Which Jira tickets would the data pipeline sync create?* | Dry-run preview: what would be created or updated, and owners with no matching Jira user |
| *Create the Jira tickets for the data pipeline sync* | Real tickets. The bot only does this when explicitly asked |
| `/lastmeetingsummary` · `/lastmeetingtodo` · `/lastmeetinguserstory` · `/meetingtojira [preview]` | Slash commands for the latest meeting |

## MCP tools

| Tool | What it does |
|---|---|
| `ingest_meeting(title, transcript, held_at?)` | Store a transcript and extract its summary, action items and user stories |
| `list_meetings(limit)` · `get_meeting(meeting_id, include_transcript?)` · `get_latest_meeting()` | Read stored meetings |
| `search_meetings(query, limit, meeting_id?)` | Hybrid search; returns excerpts with scores |
| `ask_meetings(question, limit, meeting_id?)` | Grounded answer with cited sources |
| `create_jira_tasks(meeting_id? \| meeting_title?, dry_run)` | Create or update Jira tasks for a meeting's action items (the latest meeting if none is given) |
| `delete_meeting(meeting_id, confirm_title)` | Delete a meeting and its search index. The title must match; Jira tickets are kept. Not available to the Slack agent |

The arguments and result shapes are specified in [`docs/INTEGRATION.md`](docs/INTEGRATION.md). To
connect Claude Desktop or Slackbot, see the [hub README](services/hub/README.md).

## Quality

| Layer | Command | What it covers |
|---|---|---|
| Unit and integration tests | `uv run python scripts/check.py` | ruff, then each project's tests with fakes, no network. Postgres tests run when `TEST_DATABASE_URL` is set. Same as CI |
| End-to-end (offline) | part of `check.py` ([`e2e/`](e2e)) | MCP client → hub → Jira service → fake Jira Cloud: ingest, ask, dry run, create, idempotent re-run, warnings, auth errors |
| Evals (real models) | `uv run python evals/run_evals.py` | Labelled meetings and questions, scoring action items, exact due dates, answer facts and top source ([`evals/README.md`](evals/README.md)) |
| Live check (real system) | `scripts/load_samples.py` + `scripts/live_check.py` | The running hub, Jira dry runs on your site, and the Slack agent's multi-turn conversations |
| Account smoke test | `uv run python scripts/smoke.py` | Groq, NIM, Cloudflare, Postgres, Jira and Slack credentials |

CI runs on every PR: lint, tests on Python 3.12, 3.13 and 3.14 (with a pgvector Postgres), a
secret scan over the full history, and a Docker build of each service. `main` only accepts green,
rebase-merged PRs.

## Repo layout

```
services/hub       MCP server, store, LLM, Streamlit UI, scripts (seed, re-embed)
services/slack     Slack bot: Bolt handlers, agent, MCP→LangChain bridge, manifest.yml
services/jira      Jira task service: FastAPI, sync, Jira REST v3 client, extractor
packages/common    meeting_common: settings, llm, observability, db, dates
e2e/               offline end-to-end test across all three services
evals/             labelled dataset and scorer for the real models
samples/           synthetic meetings and live checks
scripts/           run_all.py (start everything), check.py (= CI), smoke.py, load_samples.py, live_check.py
docs/              ARCHITECTURE, INTEGRATION (contract), STATUS (backlog, decisions, handoffs)
compose.yaml       all services in Docker, one .env
```

## Docs

| Doc | What's in it |
|---|---|
| [`SETUP.md`](SETUP.md) | Accounts, keys and `.env`, step by step; free-tier limits; troubleshooting |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | System view, AI stack, request flows, design choices |
| [`docs/INTEGRATION.md`](docs/INTEGRATION.md) | The contract between the services (MCP tools, `/tasks` API, shared schemas) |
| [`docs/STATUS.md`](docs/STATUS.md) | Health, known issues, backlog, decision log, handoff log |
| Each service's `README.md`, `AGENTS.md` and `docs/ARCHITECTURE.md` | That service's internals and rules |
| [`AGENTS.md`](AGENTS.md) · [`CONTRIBUTING.md`](CONTRIBUTING.md) | How to work in this repo (people and coding agents) |
| [`CHANGELOG.md`](CHANGELOG.md) · [`SECURITY.md`](SECURITY.md) | Releases; reporting and secret handling |

## Limitations

This is a proof of concept:

- Free tiers set the pace. Groq allows 8K tokens a minute, so very long transcripts fall through to
  the slower NIM fallback.
- Jira owners are matched by name through Jira's user search. Owners with no unique match stay unassigned, with a warning.

See the backlog in [`docs/STATUS.md`](docs/STATUS.md).

This repo merges three earlier repos (`poc_mcp`, `poc_slack`, `poc_jira`, now archived), with their
history.

## License

[MIT](LICENSE)
