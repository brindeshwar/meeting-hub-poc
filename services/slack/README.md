# Meeting Hub Slack Bot

Part of the [Meeting Hub POC](../../README.md) repo · [CI](https://github.com/brindeshwar/meeting-hub-poc/actions/workflows/ci.yml) · [MIT](../../LICENSE)

A Slack front end for the [meeting hub](../hub). It has no data or business logic of its own:
everything goes through the hub's MCP tools, so Slack, the Streamlit UI and any MCP client (Claude
Desktop, an IDE, …) all see the same meetings.

```
Slack ──► this bot ──MCP (HTTP)──► Meeting hub ──► Postgres
                                        └──HTTP──► Jira Task Service ──► Jira Cloud
```

## What it does

| In Slack | What happens |
|---|---|
| `@Meeting Hub who owns the rollback plan?` | A LangGraph agent picks hub tools (`ask_meetings`, `get_latest_meeting`, …), calls them, and answers in the thread |
| A direct message to Meeting Hub | Same agent, in the app's Messages tab (Slack's Agent messaging experience), replying in a thread |
| `@Meeting Hub create Jira tasks for the last meeting` | The agent calls `create_jira_tasks` (it only does this when explicitly asked) |
| `/lastmeetingsummary` | Summary of the most recent meeting |
| `/lastmeetingtodo` | Action items with owner and due date |
| `/lastmeetinguserstory` | User stories that came up |
| `/meetingtojira [preview]` | Create (or preview) Jira tasks for the latest meeting's action items |

Answers use Slack's current agent features (November 2026 platform):

- **Agent session status:** Slack's native *Working…* indicator, with a **stop button** that really
  cancels the answer.
- **Streamed answers** that appear as they're generated. Each tool call shows as a **task card**
  ("Searching meetings" → complete / error).
- **Feedback buttons** (👍 / 👎) under every answer.
- **Thread follow-ups:** the agent remembers each thread's conversation (LangGraph checkpointer in
  Postgres when `DATABASE_URL` is set, so it survives restarts), so "and who owns that?" works.

Errors are shown as friendly messages, and details go to the log, not the channel. Model: Groq
`gpt-oss-120b`, with NVIDIA NIM `nvidia/nemotron-3-ultra-550b-a55b` as automatic fallback (both free).

> **Slackbot can also use the meeting hub directly**, through Slack's Slackbot MCP client. See the hub
> README, *Use it from Slackbot*. The commented `mcp_servers` block in `manifest.yml` is ready for it.

## Setup

1. **Create the Slack app** from [`manifest.yml`](manifest.yml): <https://api.slack.com/apps> → *Create
   New App* → *From a manifest*. It declares the app as an **agent** (`agent_view`), and sets:
   - scopes: `app_mentions:read`, `chat:write`, `commands`; `assistant:write`, which Slack adds for agents;
     and the optional `im:history` (for DMs);
   - the slash commands;
   - the events `app_mention`, `message.im` and `agent_session_stopped`;
   - interactivity, for the feedback buttons.

   Some Slack AI features need a paid plan. The free [Slack Developer Program](https://api.slack.com/developer-program)
   sandbox has them.
2. **Pick a mode:**
   - **Socket mode** (default, no public URL): install the app to your workspace, then copy the Bot
     token (`xoxb-…`) and create an App-level token with `connections:write` (`xapp-…`).
   - **HTTP mode** ("Add to Slack"): set `socket_mode_enabled: false` in the manifest,
     point the URLs at your public host (e.g. ngrok), and use the client ID, client secret and signing
     secret. Users install via `https://<host>/slack/install`. Installations are stored under
     `./installations/` (gitignored).
   - **Distribution rules:** Slack's API terms (2025) make the **Slack Marketplace the only channel for
     commercial distribution**, and Socket Mode apps can't be listed there. Apps installed on other
     workspaces without a Marketplace listing get strict history rate limits; this bot doesn't read
     channel history at all (thread memory is its own).
3. **Configure and run** (requires [uv](https://docs.astral.sh/uv/), Python 3.12+, and the meeting hub
   running):

```bash
uv sync            # from the repo root; tokens go in the root .env (see SETUP.md)
uv run slack-bot
```

## Tests

```bash
uv run pytest services/slack   # fakes for Slack, the hub and the LLM; no network or credentials
```

## Layout

```
src/slack_bot/
  app.py         builds the Bolt app (socket or HTTP+OAuth) and starts it
  handlers.py    slash commands + @mention logic (plain functions, unit-tested)
  sessions.py    agent session status + stop-button cancellation
  streaming.py   streamed answers with task cards, respecting Slack's limits
  agent.py       LangGraph agent (create_agent) over the hub's MCP tools, with thread memory
  mcp_tools.py   MCP tools → LangChain tools
  hub.py         MCP client for the meeting hub
  formatting.py  Block Kit builders for slash commands
  config.py      settings from environment / .env
manifest.yml     Slack app definition
```

## Docker

```bash
docker build -f services/slack/Dockerfile -t meeting-hub-slack .   # from the repo root
docker run --env-file .env -e MCP_SERVER_URL=http://host.docker.internal:8001/mcp meeting-hub-slack
```

For the whole system: `docker compose --profile slack up --build` from the repo root.

## Documentation

| Doc | For |
|---|---|
| [`AGENTS.md`](AGENTS.md) | Rules and commands for coding agents and contributors (`CLAUDE.md` imports it) |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Components, flows, modes |
| [`docs/STATUS.md`](../../docs/STATUS.md) | Health, known issues, backlog, decisions, handoff log (this service's history up to v0.3: [`docs/STATUS.md`](docs/STATUS.md)) |
| [`docs/INTEGRATION.md`](../../docs/INTEGRATION.md) | Tools and result shapes this bot relies on |
| [`CONTRIBUTING.md`](../../CONTRIBUTING.md) · [`SECURITY.md`](../../SECURITY.md) · [`CHANGELOG.md`](../../CHANGELOG.md) | Process |
