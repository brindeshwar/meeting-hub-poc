# CLAUDE.md

@AGENTS.md

## Claude Code specifics

- The repo-wide Claude notes are in the root `CLAUDE.md`; this file only adds service-specific ones.
- Never run `create_jira_tasks` without `dry_run=true` against a real Jira, and never write to the
  user's Neon database (`DATABASE_URL`) from tests. Use `InMemoryStore`, or `TEST_DATABASE_URL` for a throwaway local Postgres.
