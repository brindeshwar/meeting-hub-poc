# Project Status: Meeting Hub POC

> Living document. **Every agent or person updates this at the end of a work session** (see
> `AGENTS.md` §5). Newest handoff entry goes on top. Keep it honest and short. Status from before the
> repos were merged: `services/*/docs/STATUS.md`.

## Health

| Check | State | As of |
|---|---|---|
| Tests (common 3, hub 47, slack 40, jira 28) | ✅ passing locally | 2026-12-09 |
| Lint / format (ruff, one root config) | ✅ clean | 2026-12-09 |
| Secret scan over the merged history | ✅ clean (Slack installation files and old `.env` removed) | 2026-12-09 |
| Docker images (built from the repo root) | ⏳ verified by CI on the first PR | 2026-12-09 |
| Live LLM / Atlas / Jira / Slack | ⛔ not verified: new free-tier accounts being set up | 2026-12-09 |

## Known issues / blockers

1. **No live credentials yet.** Accounts (Groq, NVIDIA, Cloudflare, Atlas, Jira, Slack, tracing) are
   being created; values go in the root `.env` (see `SETUP.md`).
2. **The code still calls Gemini.** The move to the free LangChain stack is the next PR (Backlog #1).
3. **Old credentials are compromised:** the first Slack app's tokens and the Google key that were in
   early Slack bot commits. Revoke them (delete the old Slack app) even though the files are gone from
   this repo's history.

## Backlog (prioritized)

| # | Item | Notes |
|---|---|---|
| 1 | Free LangChain/LangGraph stack | Groq `gpt-oss-120b`/`20b` + NVIDIA NIM fallback + Cloudflare `bge-m3` embeddings; LangGraph ingest/extraction/agent; MongoDB checkpointer; LangSmith + Langfuse |
| 2 | Evaluation datasets + `run_evals.py`, end-to-end test, `SETUP.md` | |
| 3 | Live end-to-end run | ingest → ask → `create_jira_tasks` dry run → Slack |
| 4 | Pagination / date filters for `list_meetings`; speaker filter in `search_meetings` | carried over from the hub |
| 5 | Delete-meeting tool | needs a confirmation pattern for agents |

## Decision log

| Date | Decision | Why | Alternatives rejected |
|---|---|---|---|
| 2026-12-09 | Merge the three repos into one (`meeting-hub-poc`), keeping full history | three repos meant three CIs, three lockfiles, three `.env`s and cross-repo PRs for one change; a single maintainer doesn't need the separation | a fourth "orchestration" repo over the three (still three to maintain); fresh repo without history |
| 2026-12-09 | Services stay separate packages in a uv workspace, talking only through `docs/INTEGRATION.md` | each still runs and deploys on its own; the contract keeps the boundaries honest | one package (would blur the hub/Slack/Jira boundaries) |
| 2026-12-09 | One root `.env`; service-only names get a prefix | shared secrets written once; no `HOST`/`PORT` clash | one `.env` per service |
| 2026-12-09 | Remove the leaked Slack files from history during the import | the new repo is public; rotation is still required because the old repo and clones keep them | import history as-is |
| 2026-12-09 | Tests run once per project | each service has its own `tests` package and fakes; renaming them all would churn every test file | one pytest run with renamed test packages |

## Handoff log

### 2026-12-09: Claude (Opus 5.5) · Merge into one repo
**Changed:** imported `poc_mcp`, `poc_slack` and `poc_jira` into `services/` with `git filter-repo`
(history kept, tags renamed `hub-v*`/`slack-v*`/`jira-v*`, Slack installation files and old `.env`
removed). Built a uv workspace with `packages/common`, one root `.env`, one CI workflow, root-context
Dockerfiles and `compose.yaml`, and root docs. Per-service changelogs and status files are kept as history.

**Verified:** all four test suites and ruff pass locally; gitleaks finds nothing in the merged history;
`docker compose config` is valid.

**Not verified:** anything live (no credentials yet).

**Next:** Backlog #1 (free LangChain stack), then the account setup and a live run.
