# AGENTS.md: Jira Task Service (`services/jira`)

Rules for working on this service. The repo-wide rules, commands and workflow are in the
[root `AGENTS.md`](../../AGENTS.md); read it first. `CLAUDE.md` only adds to these files.

## 1. What this service is

A small FastAPI service that turns meeting action items into Jira Cloud tasks **idempotently**. The
hub is its main caller (`POST /tasks`); it can also extract items from a raw transcript itself.

Read next: `docs/ARCHITECTURE.md` (how this service works), the root
[`docs/INTEGRATION.md`](../../docs/INTEGRATION.md) (the contract with the other services) and
[`docs/STATUS.md`](../../docs/STATUS.md) (current state and handoffs).

## 2. Commands (from the repo root)

| Task | Command |
|---|---|
| Run | `uv run jira-task-service` (http://127.0.0.1:8000, docs at `/docs`) |
| Tests | `uv run pytest services/jira` |
| Docker | `docker build -f services/jira/Dockerfile .` |

**Definition of done:** `uv run python scripts/check.py` passes.

## 3. Repo map

```
src/jira_service/
  api.py        FastAPI routes, X-API-Key check, dependency providers (get_sync_service, get_extractor)
  sync.py       TaskSyncService: one label search → bulk create / partial update; cached assignee lookups; dry run
  jira_api.py   JiraAPI: httpx client for Jira Cloud REST v3 (retry/backoff, bulk create) + to_adf()
  extractor.py  LangGraphExtractor: transcript → ActionItem[]; extract → validate → retry once → finalize
  models.py     ActionItem (shared contract), SyncRequest, TranscriptRequest, TaskResult, SyncResponse
  config.py     Settings: the ONLY place env vars are read; project key is pattern-validated
tests/          conftest.py (FakeJira over httpx.MockTransport, FakeExtractor); test_sync.py, test_api.py
main.py         compatibility shim so `uvicorn main:app` still works
```

## 4. Rules (invariants, do not break)

1. **Idempotency.** An action item's identity is the label `ai-task-<sha1(meeting_id|normalized
   summary)[:12]>`. Look up by exact label, never by fuzzy summary search. (v1 used `summary ~` and
   could overwrite unrelated tickets.)
2. **Never clear fields.** Updates only send fields the request provides. A missing due date or
   assignee leaves Jira's value alone. Summary, labels, project and issue type are never sent on update
   (Jira rejects `project`/`issuetype` edits).
3. **Assign only on an unambiguous match:** exactly one active `atlassian` (human) account.
   Otherwise leave it unassigned and add a `warnings` entry.
4. **JQL safety.** Only validated values go into JQL (project key matches `^[A-Z][A-Z0-9_]{1,19}$`,
   and the label is hex). Never interpolate user or LLM text into JQL.
5. **Errors are visible.** An extraction failure is a `502`, never an empty result. A Jira failure fails
   just that item (`status: failed`, with Jira's message). The request still returns 200 with
   per-item results.
6. **Contract.** `ActionItem`, `SyncRequest` and `SyncResponse` are defined in the hub's
   `INTEGRATION.md` and mirrored in `services/hub/src/meeting_hub/models.py`. Change them only
   together with that doc, the hub, and a BREAKING changelog entry.
7. **Jira API v3** uses Atlassian Document Format for descriptions (`to_adf`) and
   `POST /search/jql` for search (the old `/search` endpoint is removed in Jira Cloud).

**Efficiency:** keep the call budget in `docs/ARCHITECTURE.md` (one search per request, bulk create,
cached lookups). Don't add per-item round trips.

**Model:** `EXTRACT_MODEL` (Groq `openai/gpt-oss-20b`, JSON-schema structured output) with NVIDIA NIM
fallback, from `meeting_common.llm`. The graph sends validation problems (duplicates, due dates before
the meeting) back to the model once, then cleans up rather than failing.

**Tests:** no network. Use `FakeJira` (`tests/conftest.py`), which implements the subset of Jira
REST v3 we call. Extend it when you call a new endpoint. Bug fixes include a regression test.
Override FastAPI dependencies via `app.dependency_overrides`.

**Security:** never commit `.env`. Read config only via `Settings`. `SERVICE_API_KEY` comparison uses
`secrets.compare_digest`. `gitleaks` runs in pre-commit and CI.

**Style:** Python 3.12+, type hints, Pydantic v2, ruff (line length 100), `logging` not `print`.
Endpoints are sync `def` because `JiraAPI` and the extraction graph are sync. FastAPI runs them in a
threadpool.

## 5. Workflow and handoff

Branches, commits, PRs and the handoff protocol are repo-wide: see the root `AGENTS.md` §4–5. Use
this service as the commit scope (`feat(jira): …`) and write handoffs in the root `docs/STATUS.md`.

## 7. Gotchas

- Never run the service against a real Jira in tests or demos without `"dry_run": true` unless you
  intend to create tickets.
