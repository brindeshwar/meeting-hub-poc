# Architecture: Meeting Hub

## Context

The hub is the only component that owns meeting data. Every client (the Slack bot, the Streamlit UI,
or any MCP host) reaches meetings through its MCP tools. Jira writes are delegated to the Jira Task
Service. See the root [`docs/INTEGRATION.md`](../../../docs/INTEGRATION.md) for the exact contracts.

## Layers

```
            ┌──────────────────────────────── server.py ───────────────────────────────┐
 MCP ──────►│ MCPServer tools: validate/parse input → call service → map errors to ToolError│
            └─────────────────────────────────────┬─────────────────────────────────────┘
                                                  ▼
            ┌──────────────────────────────── service.py ──────────────────────────────┐
            │ MeetingService: ingest · list/get/latest · search · ask · send_to_jira    │
            └──────────┬────────────────────────┬─────────────────────────┬────────────┘
                       ▼                        ▼                         ▼
              store.py (MeetingStore)     llm.py (LLM)           jira_client.py
              ├─ PostgresStore (pgvector) └─ LangChainLLM        └─ JiraServiceClient (httpx)
              └─ InMemoryStore
```

- `server.py` has no business logic, and `service.py` has no MCP imports. This keeps the logic
  testable with plain `pytest` and reusable from other front ends.
- `MeetingStore` and `LLM` are `typing.Protocol`s. Tests use `InMemoryStore` and `FakeLLM`.
- `build_service(settings)` is the single composition root. The service object lives for the whole
  process (one Postgres connection pool, one set of LangChain models, one httpx client).

## Data model

**`meeting_records`** (one document per meeting, `MeetingRecord`)

| Field | Type | Notes |
|---|---|---|
| `meeting_id` | str | uuid4 hex, unique index |
| `title` | str | |
| `held_at` | datetime (UTC) | indexed desc; "latest meeting" = max `held_at` |
| `transcript` | str | omitted from tool responses unless `include_transcript=true` |
| `summary` | str | generated at ingest |
| `action_items` | `ActionItem[]` | generated at ingest; shared contract with Jira |
| `user_stories` | str[] | generated at ingest |
| `ingested_at` | datetime | |

**`meeting_chunks`** (searchable pieces, `Chunk`)

| Field | Type | Notes |
|---|---|---|
| `meeting_id` | str | filter field in both search indexes |
| `meeting_title` | str | denormalized, so results need no meeting lookup |
| `chunk_index` | int | |
| `text` | str | ~800 chars of `Speaker: text` lines |
| `speakers` | str[] | speakers appearing in the chunk |
| `embedding` | float[1024] | Cloudflare `@cf/baai/bge-m3` of `"<meeting title>
<chunk>"` |

`PostgresStore` creates its schema on first use (`CREATE ... IF NOT EXISTS`):
- `meetings`: `meeting_id` (PK), `held_at timestamptz` (indexed), `record jsonb`.
- `chunks`: `(meeting_id, chunk_index)` PK, `meeting_title`, `text`, `speakers text[]`,
  `embedding vector(1024)` with an **HNSW** cosine index, and a generated `tsv tsvector`
  (English, title + text) with a **GIN** index. Deleting a meeting cascades to its chunks.

## Flows

**Ingest** (`ingest_meeting`)
1. Validate title and transcript (non-empty, ≤ 200k chars). A naive `held_at` is treated as UTC.
2. `chunk_transcript` → utterances grouped into ~800-char chunks, never splitting a turn unless it is
   oversized.
3. A LangGraph graph (`MeetingService._build_ingest_graph`) runs two nodes **in the same step,
   concurrently**, then a third:
   - `extract`: `LLM.extract_insights(transcript, held_at.date())` → summary, action items, user
     stories. Relative deadlines are resolved against the **meeting date**, not today.
   - `embed`: `LLM.embed_documents([(title, chunk), …])` in batches of 50.
   - `save`: `store.save_meeting` upserts the record and replaces its chunks (re-ingesting is
     idempotent per id).
   With tracing on, each node shows up as its own span.

**Search / Ask** (`search_meetings`, `ask_meetings`): embed the question → **hybrid search** (optionally filtered by meeting) → if no hits, return a fixed "couldn't find" answer *without*
calling the LLM; otherwise generate a grounded answer from the best excerpts that fit
`ANSWER_CONTEXT_CHARS` (12,000 by default, sized for Groq's free 8K tokens/minute) and return it with
its sources.

**Jira hand-off** (`create_jira_tasks`): pick a meeting (given or latest). If it has no action items,
return early. Otherwise `POST /tasks` to the Jira service with the stored action items, `meeting_id`,
`meeting_title` and `dry_run`. The Jira service guarantees idempotency, so the hub keeps no ticket
state.

## Hybrid search

Embeddings are good at meaning but weak on exact tokens: names, acronyms, ticket keys like `POC-12`.
`SEARCH_MODE=hybrid` (the default) runs both and fuses them with reciprocal-rank fusion:

```
vec = top limit×4 by  embedding <=> query_vector               (HNSW, cosine)
txt = top limit×4 by  ts_rank_cd(tsv, any query word)          (GIN, English stemming)
score = 1/(60 + vec rank) + 1/(60 + txt rank)   FULL OUTER JOIN → top `limit`
```

One SQL round trip (`store._HYBRID_SQL`). `InMemoryStore` implements the same fusion in Python
(`store.rank()`, cosine plus an IDF-weighted keyword ranking), so service tests exercise real
behaviour without a database; `tests/test_store.py` runs the same cases against both stores. Scores in
hybrid mode are fused-rank scores (about 0.016–0.033), not cosine similarities; compare them only
within one result list. `SEARCH_MODE=vector` skips the text ranking and returns cosine similarity.

## Models

All free tiers, built in `packages/common` (`meeting_common.llm`) and `llm.LangChainLLM`:

| Task | Model | Fallback |
|---|---|---|
| Insight extraction (JSON-schema structured output) | Groq `openai/gpt-oss-20b`, reasoning `low` | NVIDIA NIM `nvidia/nemotron-3-ultra-550b-a55b` (tool-calling structured output) |
| Answers (grounded in retrieved excerpts) | Groq `openai/gpt-oss-120b`, reasoning `low` | NVIDIA NIM `nvidia/nemotron-3-ultra-550b-a55b` |
| Embeddings | Cloudflare Workers AI `@cf/baai/bge-m3`, 1024 dims, multilingual | none (retried on 429/5xx) |

Both chat providers retry 429/5xx with exponential backoff (honouring `retry-after`); Groq gets one
retry when NIM is configured so a busy minute falls through quickly. bge-m3 needs no task prefix.
Its vectors are **not compatible** with other models': after changing the embedding model or
dimensions, recreate the vector index and run `scripts/reembed_meetings.py`, which rebuilds chunks
from stored transcripts without re-running extraction. `LangChainLLM` checks the returned dimension
against `EMBEDDING_DIMENSIONS` and fails clearly on a mismatch.

## Endpoint security and Slackbot

`build_app()` wraps the MCP app in `auth.HubAuthMiddleware`:

```
request ─► bearer token == MCP_AUTH_TOKEN ? ──yes──► MCP app
            │ no
            └► X-Slack-Signature valid for SLACK_SIGNING_SECRET (≤ 5 min old)? ──yes──► MCP app
            │ no
            └► 401
```

The Slack signature is checked exactly like Slack's Events API (`v0:{ts}:{raw body}`, HMAC-SHA256,
constant-time compare). The middleware buffers the body to verify it and replays it to the MCP app. A test
checks it against Slack's documented example.

**Slackbot MCP client.** Slackbot can use the hub directly: it discovers tools over Streamable HTTP, shows
their `title`s, sorts them into read and write by `readOnlyHint`, and renders `_meta.slack.blocks`. The
Slack app needs the `mcp:connect` scope and an `mcp_servers` entry pointing at the hub's public HTTPS URL
(see the Slack bot repo's `manifest.yml`). A public hostname must be listed in `MCP_ALLOWED_HOSTS`, or the
SDK's DNS-rebinding protection answers `421`.

## Error handling

| Failure | Raised as | Client sees |
|---|---|---|
| Bad input | `ValueError` | MCP tool error with the message |
| Unknown meeting / no meetings | `MeetingNotFoundError` | tool error |
| LLM / embedding failure (after retries and fallback) | `LLMError` | tool error ("Could not extract…", "Embedding request failed…") |
| Jira service down / 4xx / 5xx | `JiraServiceError` | tool error including the service's `detail` |
| Jira not configured | `RuntimeError` | tool error |

Nothing is silently replaced by a fallback. v1 fell back to keyword matching with a fake score, and
that hid broken configuration.

## Extending

**Add a tool:** add a method to `MeetingService` (with tests in `tests/test_service.py`). Then add
a thin `@mcp.tool()` in `create_server` with a clear docstring (it becomes the tool description
that LLMs read). Add it to `EXPECTED_TOOLS` in `tests/test_server.py` and document it in
`INTEGRATION.md`.

**Swap the LLM provider:** chat providers are chosen in `meeting_common.llm.chat_models` (shared by
every service). For a different embedding provider, change `_cloudflare_embeddings` in `llm.py` (any
LangChain `Embeddings`) and keep the dimensions consistent with the index.

**Swap the database:** implement `MeetingStore`. `InMemoryStore` is the reference behaviour.

## Configuration

All settings live in `config.Settings`. See `.env.example` for the full list. Key ones:
`GROQ_API_KEY`/`NVIDIA_API_KEY`, `CLOUDFLARE_ACCOUNT_ID`/`CLOUDFLARE_API_TOKEN`, `DATABASE_URL` (blank = in memory), `MCP_HOST`/`MCP_PORT`,
`JIRA_SERVICE_URL` (empty disables Jira), `JIRA_SERVICE_API_KEY`.
