# AGENTS.md: Slack Bot (`services/slack`)

Rules for working on this service. The repo-wide rules, commands and workflow are in the
[root `AGENTS.md`](../../AGENTS.md); read it first. `CLAUDE.md` only adds to these files.

## 1. What this service is

The Slack front end. It has **no data of its own**: every answer comes from the hub's MCP tools. It
never calls the Jira service directly.

Read next: `docs/ARCHITECTURE.md` (how this service works), the root
[`docs/INTEGRATION.md`](../../docs/INTEGRATION.md) (the contract with the other services) and
[`docs/STATUS.md`](../../docs/STATUS.md) (current state and handoffs).

## 2. Commands (from the repo root)

| Task | Command |
|---|---|
| Run | `uv run slack-bot` (needs the hub running and `.env` filled in) |
| Tests | `uv run pytest services/slack` |
| Docker | `docker build -f services/slack/Dockerfile .` (whole system: `docker compose --profile slack up`) |

**Definition of done:** `uv run python scripts/check.py` passes.

## 3. Repo map

```
src/slack_bot/
  app.py         build_bolt_app(settings): Socket Mode (single token) or HTTP + Bolt OAuth; main()
  handlers.py    meeting_command / jira_command / answer (mentions + DMs) / stop_answer / record_feedback;
                 register() wires Bolt (app_mention, message.im, agent_session_stopped, feedback action)
  sessions.py    AgentSession (agents.sessions.setStatus, legacy fallback) and RunRegistry (stop button)
  streaming.py   LimitedStream: task cards + text, 12k-char rollover, 10-min timeout fallback
  agent.py       MeetingAgent.stream(): LangChain create_agent over the hub's tools; per-thread checkpointer memory
  mcp_tools.py   the hub's MCP tools as LangChain StructuredTools (our own bridge; adapters need mcp<2)
  hub.py         HubClient: MCP Streamable HTTP client; HubError for tool errors and outages
  formatting.py  Block Kit builders for slash commands, mrkdwn escaping, truncation
  config.py      Settings: the ONLY place env vars are read; validates per-mode requirements
tests/           conftest.py (FakeHub, Recorder); tests for handlers, agent, formatting
manifest.yml     Slack app definition (scopes, slash commands, events). Keep it in sync with handlers.py
```

## 4. Rules

- **Keep handlers thin and testable.** Logic goes in plain functions (`meeting_command`, …) that take
  `respond`/`client`/`hub`/`agent` as arguments. `register()` only adapts Bolt's signature.
- **No business logic here.** If you need data the hub doesn't expose, add a tool to the hub (see
  its `docs/ARCHITECTURE.md` → Extending) rather than reaching into the hub's storage or Jira from the bot.
- **Contract:** this bot relies on the tool names and result fields listed in the hub's
  `INTEGRATION.md` (`get_latest_meeting` → `title`, `held_at`, `summary`, `action_items`,
  `user_stories`; `create_jira_tasks` → `message`, `results[]`). If they change, update
  `formatting.py`/`handlers.py` and the tests together.
- **Agent safety:** the system prompt only allows `create_jira_tasks` on an explicit request and
  prefers `dry_run` for "what would…" questions. Keep that guarantee if you edit `SYSTEM_PROMPT`.
- **User-facing errors:** friendly text in Slack, details in logs. Never post stack traces or raw
  exception text from unexpected errors into a channel.
- **Agent UX (Slack, Nov 2026):** answers go through `handlers.answer`:
  - status via `sessions.AgentSession`, which calls `agents.sessions.setStatus` and falls back to the legacy
    `set_status`;
  - text and task cards through `streaming.LimitedStream`, which handles the 12,000-character and 10-minute
    limits;
  - a stop button via `agent_session_stopped` + `RunRegistry`;
  - feedback buttons.

  Always finish the stream in `finally`. A status failure must never break an answer.
- **Thread memory is the agent's checkpointer**, keyed `team:channel:thread_ts` (`handlers.thread_key`).
  Don't reintroduce `conversations.replies`: it's rate-limited for non-Marketplace apps and needs the
  history scopes this app no longer requests.
- **Don't add `assistant.threads.*` calls:** they're being replaced by `agents.sessions.*`, and
  `assistant_view` is deprecated in February 2027. This app uses `agent_view`.
- **Event contract:** `MeetingAgent.stream` yields `ToolStarted` / `ToolFinished` / `TextDelta`, mapped
  from LangGraph's `messages` + `updates` stream. Handlers and streaming depend only on these events.
- **Model:** `CHAT_MODEL` on Groq with NIM fallback (`ModelFallbackMiddleware`), set up in
  `meeting_common.llm`. Never hardcode model IDs elsewhere. Tool results are truncated
  (`max_result_chars`) and old ones cleared (`ContextEditingMiddleware`) to stay within Groq's free
  8K tokens a minute.
- **Slack limits:** section text ≤ 3000 chars (use `formatting.section`); escape `& < >` in
  user or LLM content with `formatting.escape`; ack slash commands immediately (Bolt requires
  < 3s).
- **New slash command:** add it in `handlers.py`, `manifest.yml`, the README table and the tests.
- **Tests:** no network. Use `FakeHub`, `Recorder`, and the scripted chat models in
  `tests/test_agent.py` (`ScriptedModel` for tool calls, `StreamingTextModel` for streamed text). Bug fixes include a regression test.
- **Secrets:** never commit `.env` or `installations/` (OAuth installs contain bot tokens).
  `gitleaks` runs in pre-commit and CI. Read config only via `config.Settings`.
- **Style:** Python 3.12+, type hints, ruff (line length 100), `logging` not `print`.

## 5. Workflow and handoff

Branches, commits, PRs and the handoff protocol are repo-wide: see the root `AGENTS.md` §4–5. Use
this service as the commit scope (`feat(slack): …`) and write handoffs in the root `docs/STATUS.md`.

## 7. Gotchas

- Socket Mode sets `request_verification_enabled=False` on purpose: the app-level token
  authenticates the connection, and there are no signed HTTP requests to verify.
- In HTTP mode, Bolt's built-in OAuth serves `/slack/install` and `/slack/oauth_redirect`.
  Installations and state go to `INSTALLATION_DIR` (default `./installations`, gitignored).
- `context.bot_user_id` is used to strip the bot mention. Other user mentions in the question are
  kept.
- `HubClient.connect()` turns connection failures into `HubError`, but exceptions raised by *your*
  code inside the `async with` block propagate unchanged. Don't break that (there's a test for it).
- v1 of this bot committed Slack `installations/` and a `.env`. They were removed from this repo's
  history, but the old credentials are compromised; see the root `SECURITY.md`. `installations/` is
  gitignored: keep it that way.
