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
                │ MCP server (auth, tools) ─► MeetingService ─► store (Postgres | memory)   │
                │                                          ├─► LLM (extract, embed, answer) │
                │                                          └─► Jira client ──HTTP POST /tasks──┐
                └────────────────────────────────────────────────────────────────────────────┘ │
                ┌──────────────────────── services/jira ────────────────────────────┐          │
                │ FastAPI ─► TaskSyncService (idempotent, label-based) ─► Jira REST v3 │ ◄────────┘
                └──────────────────────────────────────────────────────────────────────┘
```

- **The hub owns the data.** Transcripts, insights (summary, action items, user stories) and search
  chunks live in Postgres with pgvector (Neon; or in memory). Every client goes through the hub's MCP tools, so a new
  tool shows up in Slack, Slackbot and Streamlit without client changes.
- **The Jira service owns Jira.** It turns action items into tasks idempotently (one label per item)
  and can also extract items from a raw transcript on its own.
- **The Slack bot owns no meeting data.** It is a Slack front end: slash commands call hub tools
  directly; the agent picks hub tools with an LLM and streams its answer into the thread. It keeps
  only its own per-thread conversation memory (a LangGraph checkpointer).

## AI stack (all free tiers)

| Piece | Where | What |
|---|---|---|
| Chat models | `packages/common` (`meeting_common.llm`) | Groq `openai/gpt-oss-120b` (agent, answers) and `openai/gpt-oss-20b` (extraction), NVIDIA NIM `nvidia/nemotron-3-ultra-550b-a55b` as automatic fallback; backoff retries on 429/5xx |
| Embeddings | `services/hub` (`llm.py`) | Cloudflare Workers AI `@cf/baai/bge-m3`, 1024 dims |
| Graphs | hub ingest, Slack agent, Jira extraction | LangGraph (`StateGraph`; `create_agent` for the Slack agent) |
| Memory | `services/slack` | LangGraph checkpointer per Slack thread (Postgres or in-memory) |
| Tracing | `meeting_common.observability` | LangSmith and/or Langfuse, each on when its keys are set |
| MCP → LangChain | `services/slack` (`mcp_tools.py`) | own bridge; `langchain-mcp-adapters` requires `mcp<2` |

## Repo layout

```
services/hub     MCP server, store, LLM, Streamlit page, scripts
services/slack   Slack bot (Bolt), agent, Slack manifest
services/jira    Jira task service (FastAPI)
packages/common  code shared by the services
e2e/             offline end-to-end test across the three services
evals/           labelled dataset + scorer for the real models
samples/         synthetic meetings + live checks
docs/            system docs (this file, INTEGRATION.md, STATUS.md)
compose.yaml     all services in Docker, one .env
scripts/         run_all.py (start everything), check.py (= CI), smoke.py, load_samples.py, live_check.py
```

Each service depends only on `packages/common` and third-party packages, never on another service.
That keeps them independently runnable, testable and deployable (one Docker image each).

## Configuration

One `.env` at the repo root. Each service's `config.Settings` finds it by walking up from the
working directory and reads only the variables it declares. In Docker, `compose.yaml` passes each
container only its own variables. See `.env.example` for every name and where its value comes from.

## Request flows

- **Ingest:** client → `ingest_meeting` → chunk the transcript → (extract insights ∥ embed chunks) → store.
  Extraction resolves spoken deadlines ("by Friday") against the meeting date in code
  (`meeting_common.dates`). The model only reports the phrase.
- **Ask:** client → `ask_meetings` → hybrid search (vector + full text, reciprocal rank fusion) → LLM
  answer grounded in the hits, with sources.
- **To Jira:** client → `create_jira_tasks` (pick the meeting by `meeting_id` or `meeting_title`; dry run first) → hub `POST /tasks` → Jira service → one
  label search, bulk create, partial updates.
- **Slack agent:** mention or DM → agent session status → LLM chooses tools → task cards per tool call
  → streamed answer, with a stop button and feedback buttons.

## Testing layers

| Layer | Where | Network |
|---|---|---|
| Unit and integration tests | `services/*/tests`, `packages/common/tests` | none: fakes for LLM, Jira, Slack, MCP in-process; Postgres only with `TEST_DATABASE_URL` |
| End-to-end | `e2e/` | none: a real MCP client, hub and Jira service app, with a fake Jira Cloud over `httpx.MockTransport` |
| Evals | `evals/` | real models, in-memory store |
| Live check | `samples/` + `scripts/live_check.py` | the running system: real models, your database, Jira dry runs, the Slack agent |
