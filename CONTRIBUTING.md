# Contributing

Thanks for helping! Coding agents should read [`AGENTS.md`](AGENTS.md) first; it has the same rules
in more detail.

## Set up

```bash
uv sync                      # one .venv with every service + dev tools
cp .env.example .env         # fill in what you need; never commit .env
uv run pre-commit install    # ruff, gitleaks, lockfile checks on every commit
```

## Make a change

1. Branch from `main`: `feat/<short-name>`, `fix/…`, `docs/…`, `refactor/…`, `chore/…`, `ci/…`, `build/…`.
2. Write the code and the tests. Tests must not touch the network (no real LLM, embeddings, Jira or
   Slack); each service has fakes in its `tests/conftest.py`.
3. Run the same checks as CI: `uv run python scripts/check.py`.
4. Commit with [Conventional Commits](https://www.conventionalcommits.org), scoped by service:
   `feat(hub): add list_speakers tool`, `fix(jira): …`, `docs: …`. Mark breaking changes with `!` and a
   `BREAKING CHANGE:` footer.
5. Add a line under `## [Unreleased]` in [`CHANGELOG.md`](CHANGELOG.md) for anything user-visible.
6. Update `docs/STATUS.md` (handoff log; also backlog and decision log if relevant).
7. Open a PR and fill in the template. `main` is protected: the PR needs every CI check green and up
   to date with `main`, and resolved conversations. Merge with **Rebase and merge** (the only method
   enabled), which keeps history linear and the individual commits intact.

## Changes between services

Tool signatures, `ActionItem`, and the Jira `/tasks` payload are the contract between the services,
documented in [`docs/INTEGRATION.md`](docs/INTEGRATION.md). Change both sides and that document in the
same PR.

## Dependencies

Add with `uv add --package <service> <pkg>` (dev tools: `uv add --dev <pkg>` at the root). This updates
the service's `pyproject.toml` and the root `uv.lock`; commit both. Dependabot proposes weekly updates.

## Releasing

1. Move `[Unreleased]` entries in `CHANGELOG.md` under a new version heading with today's date.
2. Bump `version` in the root and service `pyproject.toml` files (SemVer, one version for the repo).
3. Commit `chore(release): vX.Y.Z`, tag `vX.Y.Z`, push the tag, and create a GitHub release from the
   changelog section.
