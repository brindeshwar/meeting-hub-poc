# Setup

The fastest way from a fresh clone to a working bot. **Every account here is free**, and none of
them needs a card. Plan on about 30 minutes, most of it spent in sign-up screens.

All configuration lives in **one file: `.env` at the repo root**. Each step below says which lines
to fill in. Blank values are ignored and the default is used. Never commit `.env`; it is gitignored.

## 0. Tools and clone

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/). uv installs Python
   3.12+ for you.
2. Clone the repo and create your `.env`:

   ```bash
   git clone https://github.com/brindeshwar/meeting-hub-poc.git
   cd meeting-hub-poc
   uv sync
   cp .env.example .env
   ```

3. Generate the two internal secrets and paste each into `.env`:

   ```bash
   uv run python -c "import secrets; print(secrets.token_urlsafe(32))"   # → MCP_AUTH_TOKEN
   uv run python -c "import secrets; print(secrets.token_urlsafe(32))"   # → JIRA_SERVICE_API_KEY
   ```

4. Run `uv run python scripts/smoke.py` after any step. It checks every account it has values for
   with read-only calls, and skips the rest.

## 1. LLMs: Groq (required)

1. Sign in at [console.groq.com](https://console.groq.com) and go to **API Keys**, then **Create API Key**.
   → `GROQ_API_KEY`
2. Optional but recommended: under **Settings → Data controls**, turn on **Zero Data Retention**.
3. Keep the default models: `CHAT_MODEL=openai/gpt-oss-120b` and `EXTRACT_MODEL=openai/gpt-oss-20b`.

Check it: `uv run python scripts/smoke.py groq`

## 2. LLM fallback: NVIDIA NIM (recommended)

When Groq rate-limits or fails, calls move to NVIDIA automatically.

1. Sign in at [build.nvidia.com](https://build.nvidia.com) and generate a key under **API Keys**.
   The key starts with `nvapi-`. → `NVIDIA_API_KEY`

Check it: `uv run python scripts/smoke.py nvidia`

## 3. Embeddings: Cloudflare Workers AI (required for the hub)

1. Sign up at [dash.cloudflare.com](https://dash.cloudflare.com) and open **AI → Workers AI → Use REST API**.
2. Copy the **Account ID**. → `CLOUDFLARE_ACCOUNT_ID`
3. Click **Create a Workers AI API Token** and create it. → `CLOUDFLARE_API_TOKEN`

Check it: `uv run python scripts/smoke.py cloudflare`. It should report 1024 dimensions.

## 4. Database: Neon Postgres (free)

Meetings, embeddings (vector + full-text search) and the Slack bot's thread memory live in one
Postgres database with pgvector. You can skip this for a first run: with `DATABASE_URL` blank
everything stays in memory and is lost on restart.

1. Sign up at [neon.com](https://neon.com) (GitHub or Google login, no card) and create a project.
2. Install the Neon CLI and sign in: `npm i -g neon@latest`, then `neon login`.
3. From the repo root, link the project. This writes `DATABASE_URL` (and a few `NEON_*` values)
   into `.env` and a `.neon` link file (gitignored):

   ```bash
   neon init -y --org-id <org-id> --project-id <project-id> --no-config --no-agent-setup
   ```

   `--no-config` skips Neon's `neon.ts`, which is for JavaScript apps. Or copy the connection string
   from the Neon console (**Connect**) into `DATABASE_URL` yourself.

The hub enables pgvector and creates its tables and indexes on first start; the bot creates its
memory tables the same way.

Check it: `uv run python scripts/smoke.py postgres`

## 5. Jira Cloud (free plan)

Free sites that go unused for months are deactivated and later deleted. If your old site is gone,
just make a new one; your Atlassian account (login) still works.

1. Create a free site at [atlassian.com/software/jira/free](https://www.atlassian.com/software/jira/free).
   → `JIRA_URL=https://<site>.atlassian.net`
2. Create a project (Scrum or Kanban) and note its key, e.g. `MH`. → `JIRA_PROJECT_KEY`
3. At [id.atlassian.com/manage-profile/security/api-tokens](https://id.atlassian.com/manage-profile/security/api-tokens),
   choose **Create API token**, the classic one without scopes. → `JIRA_API_TOKEN`
4. Enter the email address of that Atlassian account. → `JIRA_EMAIL`

Check it: `uv run python scripts/smoke.py jira`. The check only reads data.

## 6. Slack app (free sandbox)

1. Join the [Slack Developer Program](https://api.slack.com/developer-program) and create a
   **sandbox** workspace. You can also use any workspace where you may install apps.
2. Go to [api.slack.com/apps](https://api.slack.com/apps), then **Create New App → From a manifest**.
   Pick the workspace and paste [`services/slack/manifest.yml`](services/slack/manifest.yml).
3. Under **Basic Information → App-Level Tokens**, generate a token with scope `connections:write`.
   → `SLACK_APP_TOKEN` (`xapp-…`)
4. On the same page, copy **Signing Secret**. → `SLACK_SIGNING_SECRET`
5. Click **Install App → Install to Workspace**, then copy the **Bot User OAuth Token**.
   → `SLACK_BOT_TOKEN` (`xoxb-…`)
6. Keep `SLACK_MODE=socket`. Socket Mode needs no public URL.

Check it: `uv run python scripts/smoke.py slack`

## 7. Tracing (optional, free)

Fill in either one, or both:

- **LangSmith**: create a key at [smith.langchain.com](https://smith.langchain.com) under
  **Settings → API Keys**. → `LANGSMITH_API_KEY`, and set `LANGSMITH_TRACING=true`.
- **Langfuse**: create a project at [cloud.langfuse.com](https://cloud.langfuse.com), then
  **Settings → API Keys**. → `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`.

With neither filled in, tracing is off and costs nothing.

## 8. Run it

One command starts everything in the right order, and Ctrl-C stops it all:

```bash
uv run python scripts/run_all.py         # add --ui for Streamlit; --no-slack / --no-jira to skip one
```

Or use one terminal per service, from the repo root, in this order:

```bash
uv run jira-task-service                 # :8000
uv run meeting-hub                       # :8001, MCP at /mcp
uv run slack-bot                         # Socket Mode
uv run streamlit run services/hub/streamlit_app.py   # optional web UI
```

To load the six synthetic sample meetings and check the whole system once the hub is up (see
[`samples/README.md`](samples/README.md)):

```bash
uv run python scripts/load_samples.py
uv run python scripts/live_check.py
```

Or run everything with Docker: `docker compose up --build`. Add `--profile slack` for the bot.

**Try it:** in Slack, DM the bot or @mention it with *"What did we decide in the security incident retro?"*
Follow-up questions in the same thread keep their context.

## 9. Optional: Slackbot over MCP

Slackbot can call the hub directly as an MCP server. That needs a public HTTPS URL, such as
`ngrok http 8001`:

1. Add the ngrok hostname to `MCP_ALLOWED_HOSTS`.
2. Uncomment the `mcp_servers` block in the manifest.

See [`services/slack/README.md`](services/slack/README.md).

## Free-tier limits and what happens when you hit them

| Service | Free limit (approx.) | When it's hit |
|---|---|---|
| Groq `gpt-oss-120b` | 30 req/min, 1K req/day, 8K tokens/min | 429 → backoff retry, then NVIDIA |
| NVIDIA NIM | about 40 req/min, with frequent 429s | backoff retry, up to `LLM_MAX_ATTEMPTS` |
| Cloudflare Workers AI | 10K neurons/day (millions of embedding tokens) | ingest fails with a clear error; retry tomorrow |
| Neon Free | 1 GB storage and 100 compute-hours a month per project; sleeps after 5 idle minutes | writes fail at 1 GB; the first query after idle takes a second or two |
| Jira Free | 10 users | none for this POC |

To fit the Groq budget of 8K tokens/min, the code caps:

- answer context (`ANSWER_CONTEXT_CHARS`),
- tool output,
- old tool calls in the agent's context.

## Troubleshooting

- **`NoLLMConfiguredError` or a 503 from the Jira service**: neither `GROQ_API_KEY` nor `NVIDIA_API_KEY` is set.
- **401 from the hub**: `MCP_AUTH_TOKEN` differs between the processes. Everything reads the same root `.env`.
- **Search returns nothing**: no meetings are stored yet. Run `scripts/load_samples.py`. Without
  `DATABASE_URL`, meetings vanish when the hub restarts.
- **`SSL`/connection errors to Neon**: the free compute sleeps when idle; the first query wakes it
  (a second or two). Check `uv run python scripts/smoke.py postgres`.
- **The bot doesn't answer**: check that `SLACK_APP_TOKEN` has `connections:write` and that you
  reinstalled the app after changing the manifest.
