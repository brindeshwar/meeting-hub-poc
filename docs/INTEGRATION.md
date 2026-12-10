# Integration Contract

This document is the **single source of truth** for how the three services talk to each other. They
live in one repo now, but each still runs on its own, so the boundaries between them stay a contract.

Contract version: **0.3**. v0.3 adds endpoint authentication (clients must send the token when the hub sets
`MCP_AUTH_TOKEN`), tool titles and annotations, and Block Kit in `_meta`. Tool names, arguments and
structured results are unchanged from 0.2. Breaking changes bump this and must be listed in
`CHANGELOG.md`.

## Topology and defaults

| Component | Folder | Default address | Talks to |
|---|---|---|---|
| Meeting hub (MCP, Streamable HTTP) | `services/hub` | `http://127.0.0.1:8001/mcp` | Postgres (pgvector), Groq/NIM, Cloudflare, Jira service |
| Streamlit UI | `services/hub` | `http://127.0.0.1:8501` | hub (MCP) |
| Jira Task Service (HTTP/JSON) | `services/jira` | `http://127.0.0.1:8000` | Jira Cloud, Groq/NIM |
| Slack bot | `services/slack` | Socket Mode (no port) or `:3000` in HTTP mode | Slack, hub (MCP), Groq/NIM, Postgres (agent memory) |

**Start order for local development:** Jira service → hub → Slack bot / Streamlit.

## Environment wiring

All services read the one `.env` at the repo root, so each shared value below is written once.

| Variable | Used by | Meaning |
|---|---|---|
| `JIRA_SERVICE_URL` | hub | Jira service base URL (e.g. `http://127.0.0.1:8000`) |
| `JIRA_SERVICE_API_KEY` | hub, Jira service | shared key the hub sends as `X-API-Key` (empty = no auth). The Jira service also accepts the old name `SERVICE_API_KEY` |
| `MCP_SERVER_URL` | Slack bot, Streamlit | hub MCP endpoint, including `/mcp` |
| `MCP_AUTH_TOKEN` | hub, Slack bot, Streamlit, seed script | the same value everywhere (empty = no token auth) |
| `SLACK_SIGNING_SECRET` | hub (optional) | the Slack app's signing secret, to let Slackbot's MCP client in |

## Shared schema: `ActionItem`

Defined in `services/hub/src/meeting_hub/models.py` and mirrored in
`services/jira/src/jira_service/models.py`. Keep them identical.

```json
{
  "summary": "Write the rollback plan",      // required, 1-255 chars, imperative
  "description": "For the Atlas migration",  // optional
  "assignee": "Eve",                          // optional: name or email as spoken
  "due_date": "2025-07-08"                    // optional: YYYY-MM-DD; invalid values become null
}
```

## Hub → Jira service: `POST /tasks`

Headers: `Content-Type: application/json`, plus `X-API-Key: <key>` when configured.

Request (`SyncRequest`):
```json
{ "meeting_id": "a1b2…", "meeting_title": "Eng sync", "dry_run": false,
  "action_items": [ActionItem, …] }        // 1–50 items
```

Response `200` (`SyncResponse` / hub `JiraSyncResult`):
```json
{ "message": "1 created, 1 updated.",
  "results": [
    { "summary": "Write the rollback plan", "status": "created",
      "jira_key": "POC-12", "jira_url": "https://…/browse/POC-12",
      "message": null, "warnings": [] } ] }
```

`status` ∈ `created | updated | would_create | would_update | failed`. A per-item failure is reported
in `results` (with `message`) and does **not** fail the request.

Errors: `401` bad or missing API key · `422` validation error · `5xx` service failure. The hub turns
any non-2xx into a tool error that includes `detail`.

**Idempotency guarantee:** the same `(meeting_id, normalized summary)` always maps to the same Jira
issue (via label `ai-task-<sha1[:12]>`). Re-sending updates that issue and never clears fields that
were not provided.

Other Jira service endpoints (not used by the hub): `GET /health`,
`POST /tasks/from-transcript`, `POST /create-jira-tasks` (deprecated, plain text).

## Clients → hub: MCP tools

**Authentication.** When the hub sets `MCP_AUTH_TOKEN`, every request must carry
`Authorization: Bearer <token>`. When it sets `SLACK_SIGNING_SECRET`, requests signed by Slack
(`X-Slack-Signature`, `X-Slack-Request-Timestamp`, at most 5 minutes old) are accepted too; this is how
Slackbot's MCP client connects with *Slack identity auth*. Anything else gets `401`. With neither set the
endpoint is open, which is only acceptable on localhost.

Transport: MCP Streamable HTTP at `MCP_SERVER_URL`. Structured results: object returns arrive as the
object; list returns arrive wrapped as `{"result": [...]}`. Errors arrive as `is_error=true` (wire: `isError`)
with a readable text message.

| Tool | Arguments | Returns | Annotations |
|---|---|---|---|
| `ingest_meeting` | `title: str`, `transcript: str`, `held_at?: ISO str` | `MeetingRecord` (no transcript) | write, not idempotent |
| `list_meetings` | `limit=10` (1–20) | `MeetingRecord[]` newest first | read-only |
| `get_meeting` | `meeting_id: str`, `include_transcript=false` | `MeetingRecord` | read-only |
| `get_latest_meeting` | (none) | `MeetingRecord` (no transcript) | read-only |
| `search_meetings` | `query: str`, `limit=5`, `meeting_id?` | `SearchHit[]` (hybrid: vector + keyword) | read-only |
| `ask_meetings` | `question: str`, `limit=5`, `meeting_id?` | `Answer` | read-only |
| `create_jira_tasks` | `meeting_id?` or `meeting_title?` (exact or unique part of a title; default latest), `dry_run=false` | `JiraSyncResult` | write, idempotent, open-world |
| `delete_meeting` | `meeting_id: str`, `confirm_title: str` (must equal the meeting's title, case-insensitive) | the deleted `MeetingRecord` (no transcript) | **destructive**, idempotent |

Every tool also has a human-readable `title` ("Latest meeting", "Create Jira tasks", …), which
Slackbot shows to users.

**Block Kit for Slackbot.** `get_latest_meeting` and `create_jira_tasks` declare
`_meta.slack.supportsBlockKit` and return native Slack blocks in the result's `_meta.slack.blocks`,
alongside the unchanged structured result. Buttons use `action_id: "tool:create_jira_tasks"`, so Slackbot
calls the tool back when they're clicked: *Latest meeting → "Preview Jira tasks" (dry run) → "Create these
tickets"*. That is the human confirmation step before any Jira write. Other clients ignore `_meta`.

**Annotations** are MCP `ToolAnnotations` (`readOnlyHint`, `destructiveHint`, `idempotentHint`,
`openWorldHint`). Hosts such as Claude Desktop use them to decide when to ask the user before calling a
tool. Only `delete_meeting` is destructive. It removes the meeting and its search chunks, but not Jira
tickets, and it refuses unless `confirm_title` matches. `create_jira_tasks` never deletes or clears
Jira data.

```text
MeetingRecord { meeting_id, title, held_at (ISO), summary, action_items: ActionItem[],
                user_stories: str[], ingested_at, transcript: str|null }
SearchHit     { meeting_id, meeting_title, chunk_index, text, speakers: str[], score: float }
Answer        { answer: str, sources: SearchHit[] }
JiraSyncResult{ message: str, results: [{summary, status, jira_key?, jira_url?, message?, warnings: str[]}] }
               # the hub's message starts with the meeting title: "'Eng sync': 1 created."
```

### Who uses what

| Tool | Slack bot | Streamlit |
|---|---|---|
| `get_latest_meeting` | `/lastmeetingsummary`, `/lastmeetingtodo`, `/lastmeetinguserstory`, agent | |
| `create_jira_tasks` | `/meetingtojira [preview]`, agent (only when explicitly asked) | Meetings tab buttons |
| `ask_meetings`, `search_meetings`, `list_meetings`, `get_meeting` | agent (picked dynamically) | Ask / Meetings tabs |
| `ingest_meeting` | agent | Add meeting tab, seed script |
| `delete_meeting` | never: the agent drops destructive tools | `scripts/load_samples.py --replace` |

The Slack agent discovers tools at runtime (`list_tools`), so **new tools appear in Slack
automatically**, except tools marked `destructiveHint`, which it never gets. Their docstrings are the descriptions the model reads, so write them for an LLM. Their
`title`s become task-card titles for tools the bot doesn't know by name.

## Change procedure

1. Change the producer and its tests.
2. Update this file and bump the contract version if the change is breaking.
3. Update the consumers in the same PR (or add a Backlog item to `docs/STATUS.md`).
4. Add a `CHANGELOG.md` entry; mark it **BREAKING** if it is.
