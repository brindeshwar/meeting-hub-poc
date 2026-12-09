# Architecture: Meeting Hub POC

This is the system view. Each service's internals are in its own `docs/ARCHITECTURE.md`:
[hub](../services/hub/docs/ARCHITECTURE.md) · [Slack bot](../services/slack/docs/ARCHITECTURE.md) ·
[Jira service](../services/jira/docs/ARCHITECTURE.md). How they talk to each other:
[INTEGRATION.md](INTEGRATION.md).

## Components

```
                ┌──────────────────────── services/slack ───────────────────────┐
 Slack user ──► │ Bolt app (Socket Mode / HTTP) ─► agent (LLM + hub tools) ─────┼──MCP──┐
                └───────────────────────────────────────────────────────────────┘       │
 Slackbot / Claude Desktop / any MCP client ──────────────────────────────────────MCP──┤
 Streamlit (services/hub/streamlit_app.py) ───────────────────────────────────────MCP──┤
                                                                                         ▼
                ┌──────────────────────── services/hub ─────────────────────────────────────┐
                │ MCP server (auth, tools) ─► MeetingService ─► store (Atlas | memory)      │
                │                                          ├─► LLM (extract, embed, answer) │
                │                                          └─► Jira client ──HTTP POST /tasks──┐
                └────────────────────────────────────────────────────────────────────────────┘ │
                ┌──────────────────────── services/jira ────────────────────────────┐          │
                │ FastAPI ─► TaskSyncService (idempotent, label-based) ─► Jira REST v3 │ ◄────────┘
                └──────────────────────────────────────────────────────────────────────┘
```

- **The hub owns the data.** Transcripts, insights (summary, action items, user stories) and search
  chunks live in MongoDB Atlas (or in memory). Every client goes through the hub's MCP tools, so a new
  tool shows up in Slack, Slackbot and Streamlit without client changes.
- **The Jira service owns Jira.** It turns action items into tasks idempotently (one label per item)
  and can also extract items from a raw transcript on its own.
- **The Slack bot owns nothing.** It is a Slack front end: slash commands call hub tools directly; the
  agent picks hub tools with an LLM and streams its answer into the thread.

## Repo layout

```
services/hub     MCP server, store, LLM, Streamlit page, scripts
services/slack   Slack bot (Bolt), agent, Slack manifest
services/jira    Jira task service (FastAPI)
packages/common  code shared by the services
docs/            system docs (this file, INTEGRATION.md, STATUS.md)
compose.yaml     all services in Docker, one .env
scripts/check.py the CI checks, locally
```

Each service depends only on `packages/common` and third-party packages, never on another service.
That keeps them independently runnable, testable and deployable (one Docker image each).

## Configuration

One `.env` at the repo root. Each service's `config.Settings` finds it by walking up from the
working directory and reads only the variables it declares. In Docker, `compose.yaml` passes each
container only its own variables. See `.env.example` for every name and where its value comes from.

## Request flows

- **Ingest:** client → `ingest_meeting` → chunk transcript → (extract insights ∥ embed chunks) → store.
- **Ask:** client → `ask_meetings` → hybrid search (vector + full text, reciprocal rank fusion) → LLM
  answer grounded in the hits, with sources.
- **To Jira:** client → `create_jira_tasks` (dry run first) → hub `POST /tasks` → Jira service → one
  label search, bulk create, partial updates.
- **Slack agent:** mention or DM → agent session status → LLM chooses tools → task cards per tool call
  → streamed answer, with a stop button and feedback buttons.
