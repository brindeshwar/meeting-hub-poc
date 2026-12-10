"""End to end across the services, all in-process and offline.

    meeting -> hub (real MCP client) -> Jira task service (real FastAPI app) -> fake Jira Cloud

Only the edges are fake: the LLM (deterministic insights and answers) and Jira Cloud's REST API.
Everything in between is production code: MCP tools, MeetingService, JiraServiceClient over HTTP,
the Jira service's auth, sync and idempotency.
"""

import json
import re
from datetime import date

import httpx
import pytest
from mcp import Client
from pydantic import SecretStr

from jira_service import api as jira_api_module
from jira_service.config import Settings as JiraSettings
from jira_service.jira_api import JiraAPI
from jira_service.sync import TaskSyncService
from meeting_hub.client import unwrap_result
from meeting_hub.jira_client import JiraServiceClient
from meeting_hub.models import ActionItem, MeetingInsights, SearchHit
from meeting_hub.server import create_server
from meeting_hub.service import MeetingService
from meeting_hub.store import InMemoryStore

SERVICE_KEY = "e2e-service-key"
TRANSCRIPT = """\
David: The Atlas migration is risky. Eve, can you own the rollback plan? Next Tuesday.
Eve: Sure.
Frank: I'll automate the deploy pipeline for the orders service.
"""


class FakeLLM:
    """Deterministic stand-in for the hub's LLM (embeddings by shared words)."""

    async def embed_documents(self, docs):
        return [_vector(text) for _, text in docs]

    async def embed_query(self, query):
        return _vector(query)

    async def extract_insights(self, transcript: str, meeting_date: date) -> MeetingInsights:
        return MeetingInsights(
            summary="Migration risks; rollback plan and pipeline automation assigned.",
            action_items=[
                ActionItem(
                    summary="Write the rollback plan", assignee="Eve", due_date="2026-12-15"
                ),
                ActionItem(summary="Automate the orders deploy pipeline", assignee="Frank"),
            ],
            user_stories=[],
        )

    async def answer(self, question: str, hits: list[SearchHit], notes: str = "") -> str:
        return f"From {hits[0].meeting_title}: {notes.splitlines()[1] if notes else ''}"


def _vector(text: str, dims: int = 32) -> list[float]:
    v = [0.0] * dims
    for word in re.findall(r"[a-z]{4,}", text.lower()):
        v[sum(map(ord, word)) % dims] += 1.0
    return v


class FakeJiraCloud:
    """The slice of Jira Cloud REST v3 the sync uses: label search, user search, bulk create, edit."""

    def __init__(self) -> None:
        self.issues: dict[str, dict] = {}
        self.writes: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/rest/api/3")
        body = json.loads(request.content) if request.content else {}
        if path == "/search/jql":
            wanted = set(re.findall(r'"(ai-task-[0-9a-f]+)"', body["jql"]))
            found = [
                {"key": k, "fields": {"labels": f.get("labels", [])}}
                for k, f in self.issues.items()
                if wanted & set(f.get("labels", []))
            ]
            return httpx.Response(200, json={"issues": found})
        if path == "/user/search":
            name = request.url.params["query"]
            if name == "Frank":  # someone who isn't a Jira user
                return httpx.Response(200, json=[])
            user = {"accountId": f"acc-{name.lower()}", "displayName": name, "active": True}
            return httpx.Response(200, json=[user | {"accountType": "atlassian"}])
        if path == "/issue/bulk":
            created = []
            for update in body["issueUpdates"]:
                key = f"MH-{len(self.issues) + 1}"
                self.issues[key] = dict(update["fields"])
                self.writes.append(f"create {key}")
                created.append({"id": key, "key": key})
            return httpx.Response(201, json={"issues": created, "errors": []})
        if request.method == "PUT" and path.startswith("/issue/"):
            key = path.rsplit("/", 1)[1]
            self.issues[key].update(body["fields"])
            self.writes.append(f"update {key}")
            return httpx.Response(204)
        return httpx.Response(404, json={"errorMessages": [f"unhandled {path}"]})


@pytest.fixture
def jira_cloud(monkeypatch) -> FakeJiraCloud:
    cloud = FakeJiraCloud()
    settings = JiraSettings(
        _env_file=None,
        jira_url="https://example.atlassian.net",
        jira_email="me@example.com",
        jira_api_token="token",
        jira_project_key="MH",
        service_api_key=SecretStr(SERVICE_KEY),
    )
    monkeypatch.setattr(jira_api_module, "get_settings", lambda: settings)
    api = JiraAPI(
        settings.jira_url,
        settings.jira_email,
        "token",
        transport=httpx.MockTransport(cloud.handler),
        sleep=lambda _: None,
    )
    jira_api_module.app.dependency_overrides[jira_api_module.get_sync_service] = lambda: (
        TaskSyncService(api, "MH")
    )
    yield cloud
    jira_api_module.app.dependency_overrides.clear()


def hub(api_key: str = SERVICE_KEY) -> MeetingService:
    jira = JiraServiceClient(
        "http://jira-service",
        api_key=api_key,
        transport=httpx.ASGITransport(app=jira_api_module.app),
    )
    return MeetingService(InMemoryStore(), FakeLLM(), jira)


async def test_meeting_to_jira_tickets(jira_cloud):
    async with Client(create_server(hub())) as mcp:
        meeting = unwrap_result(
            await mcp.call_tool(
                "ingest_meeting",
                {"title": "Atlas sync", "transcript": TRANSCRIPT, "held_at": "2026-12-08"},
            )
        )
        assert [i["assignee"] for i in meeting["action_items"]] == ["Eve", "Frank"]

        answer = unwrap_result(await mcp.call_tool("ask_meetings", {"question": "rollback plan"}))
        assert answer["sources"][0]["meeting_title"] == "Atlas sync"
        assert "2026-12-15" in answer["answer"]  # grounded in the stored, resolved due date

        preview = unwrap_result(await mcp.call_tool("create_jira_tasks", {"dry_run": True}))
        assert {r["status"] for r in preview["results"]} == {"would_create"}
        assert jira_cloud.writes == []  # a dry run never writes

        created = unwrap_result(await mcp.call_tool("create_jira_tasks", {}))
        assert [r["jira_key"] for r in created["results"]] == ["MH-1", "MH-2"]
        assert jira_cloud.issues["MH-1"]["duedate"] == "2026-12-15"
        # An owner with no Jira account is reported back to the caller, not silently dropped.
        assert created["results"][1]["warnings"] == [
            "No Jira user matches 'Frank'; left unassigned."
        ]

        again = unwrap_result(await mcp.call_tool("create_jira_tasks", {}))
        assert {r["status"] for r in again["results"]} == {"updated"}  # idempotent: no duplicates
        assert len(jira_cloud.issues) == 2


async def test_wrong_service_key_is_a_readable_tool_error(jira_cloud):
    async with Client(create_server(hub(api_key="wrong"))) as mcp:
        await mcp.call_tool("ingest_meeting", {"title": "Atlas sync", "transcript": TRANSCRIPT})
        result = await mcp.call_tool("create_jira_tasks", {"dry_run": True})
    assert result.is_error
    assert "401" in result.content[0].text
    assert jira_cloud.writes == []
