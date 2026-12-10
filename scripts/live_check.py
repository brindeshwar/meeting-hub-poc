"""Check the running system against the synthetic meetings (`samples/`), with the real models.

    uv run python scripts/load_samples.py   # once: store the sample meetings
    uv run python scripts/live_check.py     # hub, Jira service and Slack agent must be configured

Runs `samples/checks.jsonl`:
- ask:   `ask_meetings` through the hub; the answer must contain the expected facts and cite the
         expected meeting first.
- jira:  `create_jira_tasks` with dry_run=true for a sample meeting, through the hub and the Jira
         service to your Jira site. Nothing is created. Owners who are Jira users must resolve.
- slack: multi-turn conversations with the Slack bot's agent (same model, tools and prompt as in
         Slack, but in-memory thread memory and no Slack transport). Follow-ups must use the thread.

Prints one line per check and exits 1 if any fail.
"""

import json
import os
import sys
import uuid
from pathlib import Path
from typing import Any

from meeting_common.aio import run
from meeting_common.settings import load_env_file

ROOT = Path(__file__).resolve().parent.parent
DASHES = str.maketrans({c: " " for c in "-‐‑‒–—―− "})
NO_JIRA_USER = "No Jira user matches"


def normalise(text: str) -> str:
    return " ".join(text.translate(DASHES).lower().split())


def has_facts(text: str, facts: list[list[str]]) -> list[str]:
    """The fact groups not found in `text` (each group: any alternative counts)."""
    found = normalise(text)
    return [group[0] for group in facts if not any(normalise(alt) in found for alt in group)]


class Report:
    def __init__(self) -> None:
        self.failures = 0

    def line(self, ok: bool, kind: str, name: str, detail: str = "") -> None:
        self.failures += not ok
        print(
            f"[{'ok' if ok else 'FAIL':4}] {kind:5} {name}{'  -> ' + detail if detail else ''}",
            flush=True,
        )


async def check_ask(hub: Any, case: dict, report: Report) -> None:
    result = await hub("ask_meetings", {"question": case["question"]})
    missing = has_facts(result["answer"], case["facts"])
    top = result["sources"][0]["meeting_title"] if result["sources"] else None
    source_ok = case["meeting"] is None or top == case["meeting"]
    detail = ""
    if missing or not source_ok:
        detail = f"missing {missing}, top source {top!r}: {result['answer'][:200]!r}"
    report.line(not missing and source_ok, "ask", case["question"], detail)


async def check_jira(hub: Any, case: dict, meetings: dict[str, dict], report: Report) -> None:
    meeting = meetings[case["meeting"]]
    result = await hub("create_jira_tasks", {"meeting_id": meeting["meeting_id"], "dry_run": True})
    rows = result["results"]
    statuses = {r["status"] for r in rows}
    mine = [
        r
        for r, item in zip(rows, meeting["action_items"], strict=False)
        if "brindeshwar" in (item.get("assignee") or "").lower()
    ]
    resolved = [r for r in mine if not any(NO_JIRA_USER in w for w in r.get("warnings", []))]
    ok = (
        len(rows) >= case["min_items"]
        and statuses <= {"would_create", "would_update"}
        and len(resolved) >= case["assigned_to_me"]
    )
    detail = f"{len(rows)} tickets {sorted(statuses)}, {len(resolved)} assigned to you"
    report.line(ok, "jira", f"{case['meeting']} (dry run)", detail)


async def check_slack(agent: Any, case: dict, report: Report) -> None:
    thread = f"live-check:{uuid.uuid4().hex}"
    for turn in case["turns"]:
        reply = await agent.run(turn["say"], thread_id=thread)
        missing = has_facts(reply.text, turn["facts"])
        tool_ok = "tool" not in turn or turn["tool"] in reply.tools_used
        detail = f"tools {reply.tools_used}"
        if missing or not tool_ok:
            detail += f", missing {missing}: {reply.text[:200]!r}"
        report.line(not missing and tool_ok, "slack", f"{case['name']}: {turn['say']}", detail)


async def main() -> int:
    from langgraph.checkpoint.memory import InMemorySaver

    from meeting_common.llm import chat_models
    from meeting_common.observability import setup_tracing
    from meeting_hub.client import call_tool
    from slack_bot.agent import MeetingAgent
    from slack_bot.config import Settings as SlackSettings
    from slack_bot.hub import HubClient

    settings = SlackSettings()
    setup_tracing(settings, "live-check")
    url = settings.mcp_server_url
    token = settings.mcp_auth_token.get_secret_value() if settings.mcp_auth_token else None

    async def hub(name: str, arguments: dict[str, Any]) -> Any:
        return await call_tool(url, name, arguments, token=token)

    model, *fallbacks = chat_models(settings, settings.chat_model, temperature=0.2)
    agent = MeetingAgent(
        HubClient(url, token=token), model, fallbacks=fallbacks, checkpointer=InMemorySaver()
    )
    meetings = {m["title"]: m for m in await hub("list_meetings", {"limit": 500})}
    cases = [
        json.loads(line)
        for line in (ROOT / "samples" / "checks.jsonl").read_text(encoding="utf-8").splitlines()
        if line
    ]
    wanted = {c["meeting"] for c in cases if c.get("meeting")}
    if missing := sorted(wanted - meetings.keys()):
        print(f"Sample meetings not loaded: {missing}. Run scripts/load_samples.py first.")
        return 1

    report = Report()
    for case in cases:
        try:
            if case["kind"] == "ask":
                await check_ask(hub, case, report)
            elif case["kind"] == "jira":
                await check_jira(hub, case, meetings, report)
            else:
                await check_slack(agent, case, report)
        except Exception as exc:  # report and keep going: one broken check shouldn't hide the rest
            report.line(
                False, case["kind"], case.get("question") or case.get("name") or "", repr(exc)
            )
    total = sum(len(c.get("turns", [None])) for c in cases)
    print(f"\n{total - report.failures}/{total} checks passed")
    return 1 if report.failures else 0


if __name__ == "__main__":
    load_env_file()
    sys.stdout.reconfigure(errors="replace")
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    sys.exit(run(main()))
