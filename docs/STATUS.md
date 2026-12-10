# Project Status: Meeting Hub POC

> Living document. **Every agent or person updates this at the end of a work session** (see
> `AGENTS.md` §5). Newest handoff entry goes on top. Keep it honest and short. Status from before the
> repos were merged: `services/*/docs/STATUS.md`.

## Health

| Check | State | As of |
|---|---|---|
| Tests (common 33, hub 72, slack 46, jira 33, e2e 2; Postgres tests need `TEST_DATABASE_URL`) | ✅ passing locally and in CI | 2026-12-10 |
| Live check (`scripts/live_check.py`, samples in Neon) | ✅ 16/16 (asks, Jira dry runs, Slack conversations) | 2026-12-10 |
| Evals (`evals/run_evals.py`, real models) | ✅ 100 % action items, due dates, answer facts, sources | 2026-12-10 |
| Lint / format (ruff, one root config) | ✅ clean | 2026-12-09 |
| Secret scan over the merged history | ✅ clean (Slack installation files and old `.env` removed) | 2026-12-09 |
| Docker images (built from the repo root) | ✅ build in CI (one required check per service) | 2026-12-09 |
| Live Groq / NIM / Cloudflare / Neon / Slack | ✅ verified end to end (Slack DM, thread memory, Postgres) | 2026-12-10 |
| Live Jira (`brindesharma.atlassian.net`, project `MH`) | ✅ dry run, create, idempotent re-run, Slack preview | 2026-12-10 |

## Known issues / blockers

1. **Jira site is on a Premium trial** until 2027-01-09, then drops to the Free plan by itself (no
   card on file). Nothing in the POC needs Premium. LangSmith/Langfuse keys are optional and not set.
   `MH-1`..`MH-4` are Jira's template samples, not ours.
2. **Old credentials were compromised:** the first Slack app's tokens and the Google key that were in
   early Slack bot commits. The old Slack apps (`poc_slack`, `ListenLoom`) were deleted on 2026-12-09,
   which revokes their tokens; revoke the old Google key too.

## Backlog (prioritized)

| # | Item | Notes |
|---|---|---|
| 1 | Upload eval runs as LangSmith/Langfuse experiments | needs their keys; tracing already works |
| 2 | Chunked extraction for very long transcripts | Groq's free 8K tokens/minute; today a long transcript falls through to NIM |
| 3 | Pagination / date filters for `list_meetings`; speaker filter in `search_meetings` | carried over from the hub |

## Decision log

| Date | Decision | Why | Alternatives rejected |
|---|---|---|---|
| 2026-12-09 | Merge the three repos into one (`meeting-hub-poc`), keeping full history | three repos meant three CIs, three lockfiles, three `.env`s and cross-repo PRs for one change; a single maintainer doesn't need the separation | a fourth "orchestration" repo over the three (still three to maintain); fresh repo without history |
| 2026-12-09 | Services stay separate packages in a uv workspace, talking only through `docs/INTEGRATION.md` | each still runs and deploys on its own; the contract keeps the boundaries honest | one package (would blur the hub/Slack/Jira boundaries) |
| 2026-12-09 | One root `.env`; service-only names get a prefix | shared secrets written once; no `HOST`/`PORT` clash | one `.env` per service |
| 2026-12-09 | Remove the leaked Slack files from history during the import | the new repo is public; rotation is still required because the old repo and clones keep them | import history as-is |
| 2026-12-09 | Free stack: Groq `gpt-oss-120b`/`20b`, NVIDIA NIM fallback, Cloudflare `bge-m3` (1024) | everything free; Groq is fast with documented limits; NIM's 429s are common but don't count against its quota, so it is a good retrying fallback; Cloudflare doesn't train on data. Mistral needs payment; Gemini is reserved for other projects | Mistral, Gemini, OpenRouter free models (50 requests/day) |
| 2026-12-09 | NIM through `ChatOpenAI` (OpenAI-compatible endpoint), not `langchain-nvidia-ai-endpoints` | typed errors and the OpenAI SDK's backoff (honours `retry-after`); the NVIDIA client raises bare `Exception`s and doesn't retry | `ChatNVIDIA` |
| 2026-12-09 | Our own MCP → LangChain tool bridge (`services/slack/mcp_tools.py`) | every `langchain-mcp-adapters` release requires `mcp<2` (0.3.1 even fails to import with mcp 2); ~50 lines on our `HubSession` | downgrade mcp to 1.x |
| 2026-12-09 | Slack thread memory is a LangGraph checkpointer, not `conversations.replies` | no rate-limited history calls, no channel history scopes, the agent also remembers its tool results | reading thread history from Slack each time |
| 2026-12-10 | Postgres + pgvector on Neon (free) instead of MongoDB Atlas, for both the hub store and Slack agent memory | one `DATABASE_URL`; HNSW vector index + full-text GIN index, fused by RRF in one SQL query; official LangGraph `AsyncPostgresSaver`; any Postgres works (CI uses `pgvector/pgvector`) | Atlas M0 (too much setup), Cloudflare Vectorize + D1 (vector-only, ~4.8K chunks free, no LangGraph saver), local SQLite (data on one PC) |
| 2026-12-10 | NIM fallback is `nvidia/nemotron-3-ultra-550b-a55b` | NIM retired `openai/gpt-oss-120b` on 2026-09-03 (410 Gone); of the tool-calling models NIM serves, Nemotron 3 Ultra answered a tool call in ~5 s and is NVIDIA's own flagship | `nemotron-3.5-lightning-30b` (faster, weaker), Kimi K3.1 Pro (~20 s), GLM-5.3 Flash (~40 s) |
| 2026-12-10 | Spoken deadlines are resolved in code; answers quote stored action items | the model got "next Wednesday"/"by Friday" wrong live (a Friday, a Sunday); code is exact for common phrases and the prompt's 14-day calendar covers the rest | trusting the model's date arithmetic; prompt rules alone (tried, still wrong) |
| 2026-12-10 | `delete_meeting` needs the meeting's title as confirmation and is never given to the Slack agent | a stale id or a misread chat message must not delete a meeting; MCP hosts confirm destructive tools with the user, but the Slack agent has no such step | a soft delete; a confirmation button in Slack (more UI for a POC) |
| 2026-12-09 | LangSmith and Langfuse both supported, each on only when its keys are set | user wanted both; switching is just `.env` | pick one |
| 2026-12-09 | Tests run once per project | each service has its own `tests` package and fakes; renaming them all would churn every test file | one pytest run with renamed test packages |

## Handoff log

### 2026-12-10: Claude (Opus 5.5) · One-command run
**Changed:** added `scripts/run_all.py` and documented it in README, SETUP and AGENTS. The children
get the original environment, not the `.env` values: with `SLACK_CLIENT_ID` set as a real environment
variable, Bolt switched to OAuth mode and ignored the bot token. Found in the first live run.

**Verified:**
- A live run started all three services in order: Jira, then hub, then Slack ("Bolt app is
  running!"). After the fix there was no OAuth warning.
- `list_meetings` and a Jira dry run went through hub → Jira service → Jira Cloud.
- Ctrl-C stopped all three, and so did closing the tab; no stray processes were left.
- `check.py` passes.

**Project state:** done. Only the optional backlog is left.

### 2026-12-10: Claude (Opus 5.5) · Exact dates in answers, delete_meeting
**Changed:**
- `ANSWER_PROMPT` and the Slack prompt now require YYYY-MM-DD dates, never a weekday alone.
- The hub's answers name the due date of each owner's item.
- New hub tool `delete_meeting(meeting_id, confirm_title)`, marked destructive. The Slack agent drops
  destructive tools.
- `load_samples.py --replace [TITLE…]`.
- New live check for the Q1 question.

**Verified:**
- The prompt change was tested in-process with 4 answers per prompt to the Q1 question: the date
  was in 1 of 4 before and 4 of 4 after.
- `check.py` passes. The Postgres delete test is skipped locally (Docker off) and runs in CI.
- Re-loaded "Design review: onboarding": Lena's Figma task is back.
- `live_check.py` 16/16.
- In Slack: the Q1 answer shows 2026-12-10; `/lastmeetingtodo` lists both tasks.

**Note:** stopping the Slack bot with Ctrl-C prints an aiohttp "Unclosed client session" traceback.
It is noise and harmless.

### 2026-12-10: Claude (Opus 5.5) · Final docs
**Changed:**
- Rewrote the root README: features, stack, quick start, a sample walkthrough, tools, quality layers,
  layout and limitations.
- Added `samples/README.md`.
- `docs/ARCHITECTURE.md`: new layout, a testing-layers table, the deadline and `meeting_title` flows.
- The hub README now documents `meeting_title`.
- SETUP points at the samples instead of `seed_meetings.py`.
- Updated the health table and renumbered the backlog.

**Plan audit:** everything in the v0.4 plan is done. The exceptions are deliberate changes, recorded in
the decision log above: Neon Postgres instead of MongoDB, and a NIM model change.
- Done: LangChain/LangGraph across all three services, Groq with NIM fallback, Cloudflare embeddings,
  Postgres checkpointer memory, LangSmith/Langfuse tracing, evals, e2e, compose and SETUP.
- Open: backlog item 1, uploading eval runs as tracing experiments.

**Verified:** `check.py` passes. Docs only; no code changed.

### 2026-12-10: Claude (Opus 5.5) · Synthetic samples and live check
**Changed:**
- `samples/meetings.jsonl`: 6 synthetic meetings. `samples/checks.jsonl`: 8 ask, 2 Jira dry-run and
  3 Slack conversation checks.
- `scripts/load_samples.py` and `scripts/live_check.py`.
- `create_jira_tasks(meeting_title=…)`. The result message names the meeting.
- The Slack prompt passes the meeting the user named.
- The "list every commitment" rule is in both extraction prompts.

**Verified:**
- Loaded the samples into Neon through the running hub.
- `live_check.py` before the fixes: 14/15. The Slack Jira preview used the latest meeting.
- After the fixes, on a second hub on :8011: 15/15 on two runs, with Jira dry runs only.
- The prompt fix: 4/4 runs found both tasks of "Design review: onboarding", against 0/4 before.
  The Jira extractor's copy of that rule was not run live.
- `check.py` passes (Docker off, so the Postgres tests skipped).

**Unfinished:**
- "Design review: onboarding" was stored before the prompt fix, so it lacks Lena's Figma task. Fix it
  by re-ingesting the meeting once a delete exists, or by renaming it.
- The user's running hub (:8001) and bot still have the old code until they restart.

**Next:** restart the services, then optionally run `live_check.py` in CI-like fashion before
releases.

### 2026-12-10: Claude (Opus 5.5) · Local folder move, owner fix
**Changed:** the working copy now lives in `D:\Projects\meeting-hub` (GitHub repo name unchanged; the
old `D:\internship` workspace and the archived `poc_*` clones are gone). Extraction prompts (hub and
Jira) now make the speaker the assignee for self-commitments ("I'll …"); the eval scorer treats
hyphens as spaces. Local `docs/*.docx` notes are gitignored.

**Verified:** from the new folder: fresh `.venv`, `scripts/check.py` (178 tests incl. Postgres and e2e),
smoke test 6/6, evals 100 % on two runs (88 % before the fix), Jira dry run through MCP, Slack DM with a
thread follow-up that previewed MH-5 via Jira.

**Next:** nothing blocking; backlog below.

### 2026-12-10: Claude (Opus 5.5) · Jira live
**Changed:** new free Jira site `brindesharma.atlassian.net` with project `MH` (key renamed from the
template's `SCRUM`); `JIRA_*` in `.env`. Hub keeps the Jira service's per-ticket warnings; the Slack
agent always previews Jira questions with `create_jira_tasks(dry_run=true)`.

**Verified live:** smoke test 6/6; MCP `create_jira_tasks` dry run → created `MH-5` (due 2026-12-15,
`ai-task-*` label) → re-run updated it, no duplicate; "No Jira user matches 'Eve'" warning reaches the
caller; Slack DM preview calls Jira and shows MH-5 as "would update" with the warning.

**Next:** nothing blocking. Backlog below.

### 2026-12-10: Claude (Opus 5.5) · Live run, due-date fix, evals, e2e
**Changed:** NIM fallback is `nvidia/nemotron-3-ultra-550b-a55b` (gpt-oss retired on NIM). Scripts and
Streamlit read the root `.env`. The Slack bot builds its Postgres checkpointer inside the event loop.
Due dates: extraction returns the spoken phrase and `meeting_common.dates` resolves it; `ask_meetings`
gives the answer model the stored action items. Slack manifest enables messaging in the Messages tab.
New `evals/` (4 meetings, 10 questions) and `e2e/` (MCP → hub → Jira service → fake Jira).

**Verified live:** smoke test of every account except Jira; hub schema created on Neon; seeding;
Slack DM answers with task cards, thread follow-ups from Postgres memory, correct action-item dates;
evals 100 %.

**Not verified:** Jira (no site yet); LangSmith/Langfuse (no keys).

**Next:** release v0.4.0, archive the old repos, then Jira last.

### 2026-12-10: Claude (Opus 5.5) · Postgres (Neon) instead of MongoDB
**Changed:** `MongoStore` is replaced by `PostgresStore` (pgvector HNSW + full-text GIN, RRF in one
SQL query; schema created on first use) and Slack thread memory by `AsyncPostgresSaver`, both through
`meeting_common.db.LazyPool` and one `DATABASE_URL` (blank = in memory). Services start their event
loops on a selector loop (`meeting_common.aio`), which psycopg needs on Windows. CI runs the Postgres
tests against a `pgvector/pgvector:pg17` service. pymongo, the Mongo checkpointer,
`create_search_indexes.py` and the stale per-service `.env.example` files are gone. The Neon project is
linked with `neon init` (connection strings in `.env`). Old Slack apps deleted.

**Verified:** store tests against InMemoryStore and a local pgvector Postgres (round trip, hybrid and
vector ranking, re-save, meeting filter); Slack memory across a checkpointer restart; Neon reachable
through the pooled URL with prepared statements (read-only check).

**Not verified:** the hub creating its schema on Neon (first real start).

**Next:** paste the remaining keys, live end-to-end run, evals; Jira last.

### 2026-12-09: Claude (Opus 5.5) · Free LangChain/LangGraph stack
**Changed:** Gemini removed everywhere. `packages/common` builds Groq-first chat models with NIM fallback
and retries, plus LangSmith/Langfuse tracing. Hub: `LangChainLLM` (Cloudflare bge-m3 embeddings,
structured extraction, budgeted answers) and a LangGraph ingest graph. Slack: `create_agent` with
fallback/limit/context-editing middleware, own MCP tool bridge, checkpointer memory per thread
(replaces Slack history; scopes trimmed, app renamed Meeting Hub). Jira: LangGraph extraction with one
feedback retry.

**Verified:** all suites pass with fake models (fallback order, retries on 429, step limit, thread memory,
truncation, extraction retry).

**Not verified:** live calls to Groq, NIM and Cloudflare (no keys yet), Atlas with 1024-dim indexes,
traces in LangSmith/Langfuse, the renamed Slack app.

**Next:** paste keys into `.env` (see `SETUP.md`), run the smoke tests in `SETUP.md`, then Backlog #2.

### 2026-12-09: Claude (Opus 5.5) · Merge into one repo
**Changed:** imported `poc_mcp`, `poc_slack` and `poc_jira` into `services/` with `git filter-repo`
(history kept, tags renamed `hub-v*`/`slack-v*`/`jira-v*`, Slack installation files and old `.env`
removed). Built a uv workspace with `packages/common`, one root `.env`, one CI workflow, root-context
Dockerfiles and `compose.yaml`, and root docs. Per-service changelogs and status files are kept as history.

**Verified:** all four test suites and ruff pass locally; gitleaks finds nothing in the merged history;
`docker compose config` is valid.

**Not verified:** anything live (no credentials yet).

**Next:** Backlog #1 (free LangChain stack), then the account setup and a live run.
