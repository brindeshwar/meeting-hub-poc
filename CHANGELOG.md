# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project uses
[Semantic Versioning](https://semver.org/).

Before v0.4.0 the services lived in three repos and had their own changelogs, kept as history in
`services/hub/CHANGELOG.md`, `services/slack/CHANGELOG.md` and `services/jira/CHANGELOG.md`
(tags `hub-v*`, `slack-v*`, `jira-v*`).

## [Unreleased]

## [0.4.5] - 2026-12-10

### Added
- `scripts/run_all.py` starts the whole system with one command. It starts the Jira service, the hub
  and the Slack bot in order, each once the previous one is listening, and prefixes their output with
  the service name. It skips services that aren't configured, `--ui` adds Streamlit, and Ctrl-C
  stops everything.

## [0.4.4] - 2026-12-10

### Added
- Hub tool `delete_meeting(meeting_id, confirm_title)`. It deletes a meeting and its search index,
  refuses unless the title matches, and leaves Jira tickets alone. It is marked destructive so MCP
  hosts confirm first, and the Slack agent never gets destructive tools.
- `scripts/load_samples.py --replace [TITLE…]` re-loads sample meetings, e.g. after an extraction fix.

### Fixed
- Answers sometimes gave a deadline as a weekday ("due Thursday") instead of the stored date. Hub
  answers and the Slack agent now always write YYYY-MM-DD, and name the due date of each owner's item.

## [0.4.3] - 2026-12-10

### Added
- `samples/`: six synthetic meetings plus `checks.jsonl`. `scripts/load_samples.py` loads them into a
  running hub (skipping titles already stored). `scripts/live_check.py` then checks the live system
  end to end: `ask_meetings` answers, Jira dry-run previews (owners must resolve to Jira users), and
  multi-turn conversations with the Slack agent.
- `create_jira_tasks` takes an optional `meeting_title` (the exact title or a unique part of it), and
  its message now starts with the meeting title.

### Changed
- The README is now the project's full overview, with a sample walkthrough, the quality layers and the
  limitations. Also added `samples/README.md` and a testing-layers section in `docs/ARCHITECTURE.md`.

### Fixed
- The Slack agent previewed the latest meeting's Jira tickets when asked about a different meeting.
  It now passes the meeting it was asked about.
- Extraction skipped one of several commitments made in a row ("I'll update the Figma flows by
  Friday"). Both extraction prompts now ask for every commitment.

## [0.4.2] - 2026-12-10

### Fixed
- Extraction left the owner empty when a speaker took a task themselves ("Julia: I'll post the job
  ads"). Both extractors (hub and Jira service) now say who the assignee is in that case.
- Evals: fact matching treats hyphens as spaces, so "dark‑mode" (non-breaking hyphen) counts as
  "dark mode".

## [0.4.1] - 2026-12-10

### Fixed
- The hub dropped the Jira service's per-ticket `warnings` (e.g. "No Jira user matches 'Eve'; left
  unassigned."), so Slack never showed them. `JiraTaskResult` now carries them, as the contract says.
- The Slack agent answered "which Jira tickets would…" from the meeting notes instead of calling
  `create_jira_tasks` with `dry_run=true`, so it couldn't show tickets that already exist.

## [0.4.0] - 2026-12-10

### Added
- **One repo for the whole system.** `poc_mcp`, `poc_slack` and `poc_jira` are merged into
  `services/hub`, `services/slack` and `services/jira`, with their full history. The old repos are
  archived.
- **uv workspace:** one `uv.lock`, one `.venv`, one ruff config, one CI workflow and one
  `compose.yaml`. Each service is still its own package and runs on its own.
- `packages/common` (`meeting_common`) for code the services share.
- **One `.env` at the repo root** for every service, with `.env.example` documenting each variable.
  Blank values now mean "use the default" in every service.
- `scripts/check.py` runs format, lint and every project's tests.
- **Evals** (`evals/`): 4 labelled meetings and 10 questions, scored with the real models for action
  items, exact due dates, answer facts and sources (`uv run python evals/run_evals.py`).
- **End-to-end test** (`e2e/`): MCP client → hub → Jira service → fake Jira Cloud, offline, in CI.
- **Free LangChain/LangGraph stack:** Groq `openai/gpt-oss-120b` (agent, answers) and `openai/gpt-oss-20b`
  (extraction) with NVIDIA NIM `nvidia/nemotron-3-ultra-550b-a55b` as automatic fallback, and Cloudflare Workers AI
  `@cf/baai/bge-m3` embeddings. Every provider retries 429/5xx with backoff.
- **LangGraph** in all three services: the hub's ingest graph (extract and embed in parallel, then save),
  the Slack agent (`create_agent` with model-call limit, context editing and provider fallback), and the
  Jira extraction graph (validate, then one retry with the problems fed back).
- **Postgres + pgvector** (free Neon project, or any Postgres) via one `DATABASE_URL`: the hub keeps
  meetings and chunks there with an HNSW vector index and a full-text index, fused by reciprocal rank
  in a single SQL query; the schema is created on first use. Without `DATABASE_URL` everything stays
  in memory.
- **Slack agent memory per thread** (LangGraph `AsyncPostgresSaver`) in the same database, so
  follow-ups survive restarts.
- **Tracing** to LangSmith and/or Langfuse, each on when its keys are set.
- A full free-tier `SETUP.md`.
- Hub: **Slackbot MCP client support:** human-readable tool titles; `get_latest_meeting` and
  `create_jira_tasks` return native Block Kit in `_meta.slack.blocks`, with a *Preview Jira tasks →
  Create these tickets* confirmation flow through `tool:` buttons.
- Hub: **endpoint authentication:** `MCP_AUTH_TOKEN` (bearer token) and/or `SLACK_SIGNING_SECRET`
  (Slack-signed requests, as sent by Slackbot with Slack identity auth). Unauthenticated requests get
  `401`. `MCP_ALLOWED_HOSTS` serves the hub through a public hostname (e.g. ngrok).
- Slack: **agent sessions** (`agents.sessions.setStatus`, native *Working…* indicator, legacy fallback),
  a **stop button** (`agent_session_stopped`), **task cards** for each tool call, **feedback buttons**,
  **direct messages** (`message.im`), and **streaming limits** (roll over before 12,000 characters, fall
  back to `chat.postMessage` after the 10-minute stream timeout).

### Changed
- **BREAKING (config):** variables are read from the root `.env`. Names that clashed between services
  are prefixed: `HOST`/`PORT` become `SLACK_HOST`/`SLACK_PORT` (Slack bot) and
  `JIRA_SERVICE_HOST`/`JIRA_SERVICE_PORT` (Jira service). The Jira service reads the shared key as
  `JIRA_SERVICE_API_KEY` (the old `SERVICE_API_KEY` still works).
- **BREAKING (when auth is enabled):** MCP clients must send `Authorization: Bearer <MCP_AUTH_TOKEN>`.
  Integration contract → 0.3.
- **BREAKING (Slack app config):** the manifest declares the app as an agent (`agent_view`), adds
  `im:history`, the `message.im` and `agent_session_stopped` events and interactivity. Apply it and
  reinstall.
- **BREAKING (LLM config):** `GOOGLE_API_KEY` and `GEMINI_*` are gone. Set `GROQ_API_KEY` and/or
  `NVIDIA_API_KEY`, and `CLOUDFLARE_ACCOUNT_ID`/`CLOUDFLARE_API_TOKEN` for the hub's embeddings.
- **BREAKING (data):** embeddings are 1024-dim `bge-m3`, and storage moved from MongoDB Atlas to
  Postgres (`DATABASE_URL`). Meetings in Atlas are not migrated: re-ingest them (or seed again).
- **BREAKING (Slack app):** renamed *Meeting Hub*; `channels:history` and `groups:history` removed
  (follow-ups use the agent's memory instead of Slack history). Reinstall from the manifest.
- Package names: `meeting-hub`, `slack-bot`, `jira-task-service`. Docker images are built from the
  repo root (`docker build -f services/<name>/Dockerfile .`).
- The hub server runs `build_app()` under uvicorn, so the auth layer can wrap it.
- Slack: slack-sdk ≥ 3.46.

### Fixed
- **Due dates:** "by Friday" / "next Tuesday" were sometimes resolved to the wrong day. Extraction now
  records the spoken phrase (`due_phrase`, never serialized) and `meeting_common.dates` resolves the
  common forms in code; the prompt also carries a 14-day calendar. `ask_meetings` answers get the
  matched meetings' stored action items, so they quote resolved dates instead of recomputing them.
- NVIDIA NIM fallback: `openai/gpt-oss-120b` was retired there (410); the default is now
  `nvidia/nemotron-3-ultra-550b-a55b`.
- Scripts and the Streamlit UI read the root `.env`; the Slack bot no longer crashes at start-up when
  `DATABASE_URL` is set.
- Slack manifest: the Messages tab allows messaging (DMs to the agent were blocked).

### Removed
- **MongoDB Atlas** (`MONGO_URI`, `MONGO_DB`, the collection/index settings, `create_search_indexes.py`,
  `pymongo`, `langgraph-checkpoint-mongodb`) and the stale per-service `.env.example` files.
- Slack OAuth installation files and an old `.env` are gone from the history (they were in early
  Slack bot commits; treat those credentials as compromised, see `SECURITY.md`).
- The unused `httpx2` dev dependency.
- `google-genai` and all Gemini code (including the Gemini 3 thought-signature handling).

[Unreleased]: https://github.com/brindeshwar/meeting-hub-poc/compare/v0.4.5...HEAD
[0.4.5]: https://github.com/brindeshwar/meeting-hub-poc/compare/v0.4.4...v0.4.5
[0.4.4]: https://github.com/brindeshwar/meeting-hub-poc/compare/v0.4.3...v0.4.4
[0.4.3]: https://github.com/brindeshwar/meeting-hub-poc/compare/v0.4.2...v0.4.3
[0.4.2]: https://github.com/brindeshwar/meeting-hub-poc/compare/v0.4.1...v0.4.2
[0.4.1]: https://github.com/brindeshwar/meeting-hub-poc/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/brindeshwar/meeting-hub-poc/releases/tag/v0.4.0
