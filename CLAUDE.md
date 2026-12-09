# CLAUDE.md

@AGENTS.md

## Claude Code specifics

- `AGENTS.md` (imported above) holds the shared rules; put anything that applies to every agent
  there. This file is only for Claude-specific workflow.
- Use plan mode for anything that changes `docs/INTEGRATION.md` or more than one service.
- Before finishing: run `uv run python scripts/check.py` and report the actual result, then add a
  Handoff entry to `docs/STATUS.md`.
- Never create real Jira tickets (always `dry_run: true` unless the user asked for real ones), and
  never point tests at the user's Neon database (`DATABASE_URL`). Postgres tests use `TEST_DATABASE_URL`, a throwaway local database they drop tables in.
