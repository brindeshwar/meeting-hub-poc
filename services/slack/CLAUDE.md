# CLAUDE.md

@AGENTS.md

## Claude Code specifics

- The repo-wide Claude notes are in the root `CLAUDE.md`; this file only adds service-specific ones.
- Never send messages to real Slack channels from tests; use the fakes in `tests/conftest.py`.
- Keep `manifest.yml` in sync with the handlers (scopes, events, slash commands).
