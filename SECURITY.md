# Security Policy

## Reporting a vulnerability

Please **do not** open a public issue. Use GitHub's private
[security advisory form](../../security/advisories/new) or email the maintainer. You'll get a
response within a few days.

## Supported versions

Only the latest release on `main` receives fixes.

## Handling secrets

The services use API keys and tokens (Groq, NVIDIA, Cloudflare, Jira, Slack, and
optionally LangSmith/Langfuse).

- Secrets live only in the repo-root `.env` (gitignored) or in your deployment's secret store.
  `.env.example` lists variable **names** only. In Docker, `compose.yaml` passes each container only
  the variables that service needs.
- `gitleaks` runs as a pre-commit hook and in CI, over the full history.
- If a secret is ever committed, even in a commit that was later reverted, treat it as leaked:
  **rotate it first**, then clean the history (`git filter-repo`) if needed. Deleting the file in a
  new commit does not remove it from history.
- Never paste secrets into issues, PRs, logs, test fixtures or agent prompts.

## Known historical exposure

Early v1 commits of the Slack bot (before this repo existed) contained Slack OAuth installation
files and a `.env`. Those files were **removed from the history when the services were merged into
this repo**, but the original repository and any clones still hold them, so every credential from
that period is treated as compromised: the old Slack app's tokens and secrets, and the Google API key
in that `.env`. The current setup uses a new Slack app and new keys.

## Service notes

**Hub (`services/hub`)**
- **MCP endpoint auth:** set `MCP_AUTH_TOKEN` (bearer token for our clients) and/or
  `SLACK_SIGNING_SECRET` (Slack-signed requests from Slackbot's MCP client) before the hub is
  reachable from anywhere but localhost. With neither set the endpoint is open, and it binds to
  `127.0.0.1` by default. Slack signatures older than 5 minutes are rejected (replay protection), and
  comparisons are constant-time.
- `_meta.slack` caller identity in requests is ordinary JSON. Trust it only on requests whose Slack
  signature verified.

**Jira service (`services/jira`)**
- Set `JIRA_SERVICE_API_KEY` whenever the service is reachable by anything other than the local hub.
  The hub sends it as `X-API-Key`; it's compared in constant time.
- The Jira API token acts with the full permissions of its user. Use a dedicated account limited to
  the target project where possible.
- No user- or LLM-provided text is ever placed into JQL.

**Slack bot (`services/slack`) and Slack data**

Slack's API Terms (May and October 2025) restrict how apps store, use and share data from Slack APIs:

- **The bot stores its own thread conversations** (the questions people asked it, tool results and its
  answers) as LangGraph checkpoints, so follow-ups have context. With `DATABASE_URL` set they're kept in
  Postgres (the `checkpoint*` tables) **until you delete them**; otherwise they live in memory until the
  bot restarts. To erase all remembered threads, truncate those tables. It doesn't read or store other channel messages.
- Each question and that thread's context are sent to the LLM providers (Groq, and NVIDIA NIM on
  fallback). Turn on Groq's zero data retention in its console. Keep the bot internal to your own
  workspace unless you've checked each provider's terms for other organisations' data.
- **Commercial distribution** of a Slack app is only allowed through the Slack Marketplace.

## LLM providers and tracing

- Meeting transcripts and questions go to Groq (and to NVIDIA NIM when Groq fails); transcript chunks go
  to Cloudflare Workers AI for embeddings. Cloudflare doesn't train on customer data; enable zero data
  retention in the Groq console.
- LangSmith and Langfuse, when their keys are set, receive full prompts and outputs (transcripts
  included). Leave them off for real meetings unless that's acceptable.
