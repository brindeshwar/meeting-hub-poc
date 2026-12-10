"""Load the synthetic meetings in `samples/meetings.jsonl` into a running hub.

    uv run python scripts/load_samples.py

Goes through the hub's MCP `ingest_meeting` tool, so the meetings are extracted, embedded and stored
exactly like real ones (in the database `DATABASE_URL` points at). Meetings whose title already
exists are skipped, so running it twice doesn't create duplicates.

    uv run python scripts/load_samples.py --replace                      # re-load every sample
    uv run python scripts/load_samples.py --replace "Design review: onboarding"   # just this one

`--replace` deletes the stored sample (hub tool `delete_meeting`) and ingests it again, e.g. after an
extraction fix. Jira tickets already created from it are not touched.
"""

import argparse
import json
import os
import sys
from pathlib import Path

from meeting_common.aio import run
from meeting_common.settings import load_env_file
from meeting_hub.client import HubToolError, call_tool

SAMPLES = Path(__file__).resolve().parent.parent / "samples" / "meetings.jsonl"


async def main(url: str, token: str | None, replace: list[str] | None) -> None:
    meetings = [
        json.loads(line) for line in SAMPLES.read_text(encoding="utf-8").splitlines() if line
    ]
    stored = await call_tool(url, "list_meetings", {"limit": 500}, token=token)
    existing = {m["title"]: m["meeting_id"] for m in stored}
    if replace is not None:
        unknown = set(replace) - {m["title"] for m in meetings}
        if unknown:
            raise SystemExit(f"Not sample titles: {sorted(unknown)}")
    for m in meetings:
        if (
            replace is not None
            and (not replace or m["title"] in replace)
            and m["title"] in existing
        ):
            await call_tool(
                url,
                "delete_meeting",
                {"meeting_id": existing.pop(m["title"]), "confirm_title": m["title"]},
                token=token,
            )
            print(f"deleted {m['title']}")
        if m["title"] in existing:
            print(f"skip    {m['title']} (already stored)")
            continue
        record = await call_tool(
            url,
            "ingest_meeting",
            {"title": m["title"], "transcript": m["transcript"], "held_at": m["held_at"]},
            token=token,
        )
        print(f"loaded  {m['title']} ({m['held_at'][:10]})")
        for item in record["action_items"]:
            owner = item.get("assignee") or "unassigned"
            print(f"        - {item['summary']} ({owner}, due {item.get('due_date') or '-'})")


if __name__ == "__main__":
    load_env_file()
    sys.stdout.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default=os.getenv("MCP_SERVER_URL") or "http://127.0.0.1:8001/mcp")
    parser.add_argument(
        "--replace",
        nargs="*",
        metavar="TITLE",
        help="delete and re-load these sample meetings (all of them when no title is given)",
    )
    args = parser.parse_args()
    try:
        run(main(args.url, os.getenv("MCP_AUTH_TOKEN"), args.replace))
    except HubToolError as exc:
        raise SystemExit(f"Loading failed: {exc}") from None
