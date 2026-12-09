# AGENTS.md: Meeting Hub (`services/hub`)

Rules for working on this service. The repo-wide rules, commands and workflow are in the
[root `AGENTS.md`](../../AGENTS.md); read it first. `CLAUDE.md` only adds to these files.

## 1. What this service is

The **hub** of the system: an MCP server that stores meeting transcripts, extracts summaries,
action items and user stories, answers questions with hybrid (vector + keyword) search, and sends
action items to the Jira service. The Slack bot, Streamlit and any MCP client use it.

Read next: `docs/ARCHITECTURE.md` (how this service works), the root
[`docs/INTEGRATION.md`](../../docs/INTEGRATION.md) (the contract with the other services) and
[`docs/STATUS.md`](../../docs/STATUS.md) (current state and handoffs).

## 2. Commands (from the repo root)

| Task | Command |
|---|---|
| Run the MCP server | `uv run meeting-hub` (serves `http://127.0.0.1:8001/mcp`) |
| Run without a database | leave `DATABASE_URL` blank, then `uv run meeting-hub` |
| Postgres store tests | `TEST_DATABASE_URL=postgresql://…` (throwaway DB with pgvector), then `uv run pytest services/hub` |
| Web UI | `uv run streamlit run services/hub/streamlit_app.py` |
| Seed sample meetings | `uv run python services/hub/scripts/seed_meetings.py` (server must be running) |
| Tests | `uv run pytest services/hub` |
| Docker | `docker build -f services/hub/Dockerfile .` |

**Definition of done:** `uv run python scripts/check.py` passes.

## 3. Repo map

```
src/meeting_hub/
  server.py       MCP tool definitions only (thin). create_server(service), build_service(settings), main()
                  (host/port are passed to `run()`, not the constructor, in mcp 2.x)
  service.py      MeetingService: all business logic (ingest runs as a LangGraph graph). Must NOT import mcp.
  store.py        MeetingStore protocol + PostgresStore (pgvector HNSW + full-text, RRF in SQL) + InMemoryStore (same fusion in Python)
  llm.py          LLM protocol + LangChainLLM (Cloudflare embeddings; Groq/NIM extraction and answers)
  chunking.py     transcript → utterances → ~800-char chunks (pure functions)
  jira_client.py  JiraServiceClient (httpx) → Jira service POST /tasks
  client.py       tiny MCP client (Streamlit + seed script)
  models.py       Pydantic models. ActionItem / JiraSyncResult are part of the contract between services
  config.py       Settings (pydantic-settings). The ONLY place env vars are read
streamlit_app.py  UI; talks to the server through MCP only
scripts/          seed_meetings.py, reembed_meetings.py
tests/            conftest.py (FakeLLM, fixtures), unit + in-memory MCP end-to-end tests
```

## 4. Rules

**Architecture**
- Keep the layering: `server.py` → `service.py` → (`store.py`, `llm.py`, `jira_client.py`).
  New logic goes in `service.py`; MCP tools only parse input, call the service, and map expected
  errors to `ToolError`.
- Depend on protocols (`MeetingStore`, `LLM`), not concrete classes, so tests can use fakes.
- Never swallow errors or return fake "fallback" results. Raise a clear exception. Expected failures
  become readable MCP tool errors.
- Read configuration only through `config.Settings`. Never call `os.getenv` elsewhere.
- Use `logging`, never `print` (scripts excepted).

**Slackbot**
- Every tool needs a human-readable `title` and correct `readOnlyHint`; Slackbot shows and sorts tools
  by them (a test enforces titles). Block Kit for Slackbot goes in `_meta.slack.blocks` via
  `server._with_blocks`; a button that writes must sit behind a dry-run preview.

**Contract (between services)**
- Tool names, parameters and return shapes, `ActionItem`, and the `/tasks` payload are a **public
  contract** used by the Slack bot and the Jira service. Changing them is a breaking change. In the
  same PR:
  1. update the root `docs/INTEGRATION.md`,
  2. add a root `CHANGELOG.md` entry under **Changed/Removed** marked **BREAKING**,
  3. update the consumers (`services/slack`, `services/jira`).
- Adding a new tool or optional parameter is not breaking; still document it in `INTEGRATION.md`.

**Data**
- Embedding model and dimensions (`@cf/baai/bge-m3`, 1024) must match the stored vectors. Changing the
  model means running `scripts/reembed_meetings.py` (vector spaces are incompatible across models);
  changing dimensions also means recreating the vector index. Record it in the decision log.
- Model defaults live in `meeting_common.llm.LLMSettings` (`CHAT_MODEL` gpt-oss-120b for answers,
  `EXTRACT_MODEL` gpt-oss-20b for extraction, NIM fallback) and `config.py` (embeddings). Never
  hardcode model IDs elsewhere. Every LLM call passes `run_config(...)` so it is traced.
- Mind the free-tier budgets: Groq allows 8K tokens a minute, so answer context is capped by
  `ANSWER_CONTEXT_CHARS`.
- Keep search efficient: chunks carry `meeting_title`, so search must not query meetings per hit (a
  test enforces it).

**Tests**
- No network in tests: no real LLM, embeddings, Jira or HTTP. Use `FakeLLM`, `InMemoryStore`,
  `httpx.MockTransport`, and LangChain fakes (`GenericFakeChatModel`, `RunnableLambda`) for `LangChainLLM`.
- Every bug fix comes with a test that fails without the fix.
- MCP-level behaviour is tested with `async with mcp.Client(create_server(service)) as client:`
  (mcp 2.x connects to an `MCPServer` instance in-process).

**Security**
- Endpoint auth lives in `auth.py` (bearer token or Slack signature). Never weaken it, and never trust
  `_meta.slack` identity unless the request's Slack signature verified.
- Never commit `.env`, tokens, keys, or connection strings. `.env.example` holds names only.
  `gitleaks` runs in pre-commit and CI.
- Never paste secrets into docs, logs, tests or commit messages.

**Style**
- Python 3.12+, type hints everywhere, Pydantic v2 models for data crossing a boundary.
- Ruff (lint + format, line length 100) is the style authority. Match the surrounding code's comment
  density. Comments explain *why*, not *what*.

## 5. Workflow and handoff

Branches, commits, PRs and the handoff protocol are repo-wide: see the root `AGENTS.md` §4–5. Use
this service as the commit scope (`feat(hub): …`) and write handoffs in the root `docs/STATUS.md`.

## 7. Gotchas

- **Windows:** never create a top-level folder named `MCP`/`Mcp`. The filesystem is case-insensitive,
  so tools like ruff then treat the `mcp` package as first-party (v1 had exactly this).
- `MCPServer` (mcp 2.x; formerly `FastMCP`) turns on DNS-rebinding protection when bound to `127.0.0.1`. In Docker it binds
  `0.0.0.0` (`MCP_HOST`) so other containers can reach `http://hub:8001/mcp`.
- `MCPServer` wraps non-object return values as `{"result": ...}`. `client.unwrap_result` handles it.
- `held_at` is `timestamptz` and the record is JSONB; keep timestamps tz-aware (UTC) on the way in.
- The `chunks.embedding` column is `vector(EMBEDDING_DIMENSIONS)`. Changing dimensions means dropping `chunks` (the hub recreates it) and re-embedding.
- On Windows, psycopg async needs a selector event loop: start event loops with `meeting_common.aio.run` / `UVICORN_LOOP`, never plain `asyncio.run`.
