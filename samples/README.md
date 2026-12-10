# Samples

Synthetic meetings for trying the system and for the live check. Every name, company and incident is
made up.

| File | What it holds |
|---|---|
| `meetings.jsonl` | Six meetings (30 Nov to 9 Dec 2026): sprint planning, support review, security incident retro, Q1 roadmap, data pipeline sync, onboarding design review. Each has decisions, several owners, spoken deadlines and user stories |
| `checks.jsonl` | What `scripts/live_check.py` checks (16): `ask` (facts and top source), `jira` (dry-run preview and owner resolution) and `slack` (multi-turn agent conversations) |

```bash
uv run python scripts/load_samples.py   # hub must be running; already-stored titles are skipped
uv run python scripts/load_samples.py --replace "Design review: onboarding"   # re-load one (or all, with no title)
uv run python scripts/live_check.py     # exits 1 if any check fails
```

Meetings go into whatever database the hub uses (`DATABASE_URL`). Jira checks are always dry runs.
Some action items belong to "Brindeshwar", the repo owner's Jira user, so the Jira checks can test
owner matching. Change that name in both files to match your own Jira user.
