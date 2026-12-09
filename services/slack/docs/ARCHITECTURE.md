# Architecture: Slack Bot

## Context

A thin Slack adapter over the meeting hub. All meeting data, AI extraction and Jira writes live in
other services. This bot turns Slack events into hub tool calls and the results into Block Kit
messages. Contract: [`docs/INTEGRATION.md`](../../../docs/INTEGRATION.md).

## Components

```
Slack ─(Socket Mode | HTTP+OAuth)─► Bolt AsyncApp ──► handlers.register()
                                                       ├─ /lastmeeting* ─► meeting_command ─► HubClient.call("get_latest_meeting")
                                                       ├─ /meetingtojira ─► jira_command   ─► HubClient.call("create_jira_tasks", dry_run?)
                                                       └─ app_mention/DM ─► answer ─► MeetingAgent.stream()
                                                                                             │
          LangChain create_agent (Groq → NIM fallback) ◄── hub tools via mcp_tools.py ───────┤
                                    thread memory ◄── LangGraph checkpointer (Postgres | memory)┘
```

| Module | Responsibility |
|---|---|
| `app.py` | Composition root. Builds Bolt in Socket or HTTP+OAuth mode, wires `HubClient` and `MeetingAgent`, starts the server |
| `handlers.py` | Slack behaviour as plain async functions plus `register()` |
| `agent.py` | `create_agent` with middleware: model-call limit (6 steps), context editing (clears old tool results), provider fallback. Streams LangGraph `messages` + `updates` and yields `ToolStarted` / `ToolFinished` / `TextDelta` events. A checkpointer keyed by Slack thread is the conversation memory |
| `mcp_tools.py` | The hub's MCP tools as LangChain `StructuredTool`s (JSON schema passed through; `HubError` becomes an error tool result; long results truncated) |
| `hub.py` | MCP client. One session per command, or one per agent run (reused across tool calls) |
| `formatting.py` | Block Kit for slash commands, escaping, truncation |
| `config.py` | Settings with per-mode validation |

## Flows

**Slash command** (`/lastmeetingsummary` etc.): `ack()` immediately → `get_latest_meeting` →
format → `respond(response_type="in_channel")`. Hub errors are sent back *ephemeral* (only the
caller sees them). `respond` uses the response URL, so the bot doesn't need to be in the channel.

**`/meetingtojira [preview]`**: `preview` → `dry_run=true`. Results show status, a ticket link, and
any assignee warnings.

**Mention or DM** (`handlers.answer`, streamed):
1. Strip the bot's own mention. An empty question gets the help text. DMs (`message.im`) take the same path
   via `is_user_dm`, which skips edits, joins and our own messages.
2. **Thread follow-ups:** the agent's checkpointer keeps each thread's conversation (questions, tool
   results, answers) under `team:channel:thread_ts`, so "and who owns that?" works without reading Slack
   history. With `DATABASE_URL` it lives in Postgres (`AsyncPostgresSaver`, tables
   created on first use) and survives restarts; otherwise it's in-process. Messages people post in the thread without mentioning the bot aren't seen.
3. **Agent session:** `agents.sessions.setStatus(processing, title=question)` gives Slack's native
   *Working…* UI and stop button. If the app isn't declared as an agent, this falls back once to Bolt's
   `set_status`, the legacy `assistant.threads.setStatus` call, which Slack keeps through its compatibility bridge.
4. `MeetingAgent.stream(question, thread_id=…)` streams into a `LimitedStream` (Bolt's `say_stream`):
   - **text** → appended as Markdown immediately (model reasoning is never shown);
   - **tool calls** → a `task_update` chunk (*Searching meetings* · in_progress → complete/error) around the
     hub call; tool errors reach the model as error tool results so it can explain them.
   - Hitting the step limit ends the run cleanly with a short apology.
5. `finish()` in `finally`: `chat.stopStream(session_status="active", blocks=[feedback buttons])`. A
   `HubError` appends a "couldn't reach the hub" line; other exceptions append a generic message (details
   are logged, never posted).

**Stop button:** the running answer registers its task in `RunRegistry` under (channel, thread). An
`agent_session_stopped` event cancels it. The answer catches the cancellation, appends *Stopped.* and still
closes the stream. If nothing is running, the session is simply set to `active`.

**Streaming limits** (`streaming.LimitedStream`): Slack allows 12,000 Markdown characters and 10 minutes per
streamed message. At about 11,000 characters the stream is stopped with `session_status="processing"` and a
new one continues in the same thread. `msg_too_long` triggers the same rollover, and
`message_not_in_streaming_state` (timeout) switches to `chat.postMessage`.

**Feedback:** `feedback_buttons` (action `answer_feedback`) are logged and acknowledged with an ephemeral
"Thanks".

## Why the agent discovers tools dynamically

The bot hardcodes no tool list for the agent, so a new hub tool becomes usable from Slack without a
bot release. The tool's docstring is what the model reads. Slash commands do hardcode their tool,
because their output format depends on the result shape.

## Modes

| | Socket Mode (default) | HTTP mode |
|---|---|---|
| Workspaces | one (token in `.env`) | many ("Add to Slack") |
| Public URL | not needed | needed (`/slack/events`, `/slack/install`, `/slack/oauth_redirect`) |
| Auth | `SLACK_BOT_TOKEN` + `SLACK_APP_TOKEN` | signing secret + client ID/secret; installs in `INSTALLATION_DIR` |

Scopes (both modes): `app_mentions:read`, `chat:write` (messages, streaming, sessions, status), `commands`,
`assistant:write` (added by Slack when the app is declared an agent), and the **optional** (`bot_optional`)
`im:history` (DMs). No channel history scopes: thread memory is the agent's own. See `manifest.yml`.

Socket Mode suits development and internal use. Slack recommends HTTP for production, and Socket Mode apps
can't be listed on the Marketplace, which is the only allowed channel for commercial distribution.

## Models

Groq `openai/gpt-oss-120b` (reasoning `low`) with NVIDIA NIM `nvidia/nemotron-3-ultra-550b-a55b` as automatic
fallback, both free tiers. gpt-oss is reliable at tool calling; Groq serves it fast. Each provider
retries 429/5xx with backoff.

## Changes from v1

v1 mixed a hand-written OAuth flow (never wired to the running bot) with a hardcoded token, passed
the signing secret as a literal string, `await`ed a synchronous Gemini call (every mention failed),
and answered slash commands from hardcoded sample data. See `CHANGELOG.md` 0.2.0.
