"""The LangGraph agent with scripted fake chat models and the fake hub (no network)."""

from typing import Any

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from mcp.types import Tool

from slack_bot.agent import (
    NO_ANSWER_REPLY,
    STEP_LIMIT_REPLY,
    MeetingAgent,
    TextDelta,
    ToolFinished,
    ToolStarted,
)
from slack_bot.hub import HubError
from tests.conftest import FakeHub


class ScriptedModel(BaseChatModel):
    """Returns the scripted messages in order; records what it was sent. Supports tools."""

    script: list[Any]
    seen: list[list[BaseMessage]] = []
    bound_tools: list[str] = []

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, **kwargs):
        self.bound_tools = [t.name if hasattr(t, "name") else t["name"] for t in tools]
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        self.seen.append(list(messages))
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return ChatResult(generations=[ChatGeneration(message=step)])


class StreamingTextModel(GenericFakeChatModel):
    """Streams its text answer in pieces, like a real provider; never calls tools."""

    def bind_tools(self, tools, **kwargs):
        return self


def call(name: str, args: dict | None = None, id: str = "call-1") -> AIMessage:
    return AIMessage("", tool_calls=[{"name": name, "args": args or {}, "id": id}])


async def collect(agent: MeetingAgent, question: str, thread_id: str = "T:C:1"):
    return [event async for event in agent.stream(question, thread_id=thread_id)]


def text_of(events) -> str:
    return "".join(e.text for e in events if isinstance(e, TextDelta))


async def test_streams_text_deltas_from_a_streaming_model():
    model = StreamingTextModel(messages=iter([AIMessage("Eve owns it.")]))
    events = await collect(MeetingAgent(FakeHub(), model), "who?")
    deltas = [e for e in events if isinstance(e, TextDelta)]
    assert len(deltas) > 1  # streamed in pieces, not one blob
    assert text_of(events) == "Eve owns it."


async def test_tool_call_produces_task_events_and_feeds_the_result_back():
    hub = FakeHub({"ask_meetings": {"answer": "Eve owns rollback", "sources": []}})
    model = ScriptedModel(
        script=[call("ask_meetings", {"question": "who owns rollback?"}), AIMessage("Eve.")]
    )
    events = await collect(MeetingAgent(hub, model), "who owns rollback?")

    assert events[0] == ToolStarted("call-1", "ask_meetings", "Searching meetings")
    assert events[1] == ToolFinished("call-1", "ask_meetings", "Searching meetings", ok=True)
    assert text_of(events) == "Eve."
    assert hub.calls == [("ask_meetings", {"question": "who owns rollback?"})]
    tool_reply = model.seen[1][-1]
    assert isinstance(tool_reply, ToolMessage) and "Eve owns rollback" in tool_reply.content
    assert set(model.bound_tools) == {"ask_meetings", "get_latest_meeting", "create_jira_tasks"}


async def test_tool_errors_are_given_to_the_model_and_marked_failed():
    hub = FakeHub({"create_jira_tasks": HubError("Jira is down")})
    model = ScriptedModel(script=[call("create_jira_tasks"), AIMessage("Jira is down, sorry.")])
    events = await collect(MeetingAgent(hub, model), "make tickets")

    finished = next(e for e in events if isinstance(e, ToolFinished))
    assert finished.ok is False and finished.title == "Talking to Jira"
    assert "Jira is down" in model.seen[1][-1].content


async def test_unknown_tools_use_the_hub_title():
    hub = FakeHub({"list_speakers": ["Eve"]})
    hub.tools.append(
        Tool(name="list_speakers", title="List speakers", inputSchema={"type": "object"})
    )
    model = ScriptedModel(script=[call("list_speakers"), AIMessage("Eve.")])
    events = await collect(MeetingAgent(hub, model), "who spoke?")
    assert events[0].title == "List speakers"


async def test_destructive_hub_tools_are_never_given_to_the_agent():
    from mcp.types import ToolAnnotations

    hub = FakeHub()
    hub.tools.append(
        Tool(
            name="delete_meeting",
            inputSchema={"type": "object"},
            annotations=ToolAnnotations(destructive_hint=True),
        )
    )
    model = ScriptedModel(script=[AIMessage("Done.")])
    await collect(MeetingAgent(hub, model), "delete the last meeting")
    assert "delete_meeting" not in model.bound_tools
    assert "ask_meetings" in model.bound_tools


async def test_follow_up_in_the_same_thread_remembers_the_conversation():
    model = ScriptedModel(script=[AIMessage("Eve writes the rollback plan."), AIMessage("Eve.")])
    agent = MeetingAgent(FakeHub(), model)
    await collect(agent, "what was decided about rollback?", thread_id="T:C:42")
    await collect(agent, "and who owns that?", thread_id="T:C:42")

    second_call = [m.content for m in model.seen[1]]
    assert "what was decided about rollback?" in second_call
    assert "Eve writes the rollback plan." in second_call


async def test_other_threads_do_not_share_memory():
    model = ScriptedModel(script=[AIMessage("first"), AIMessage("second")])
    agent = MeetingAgent(FakeHub(), model)
    await collect(agent, "question one", thread_id="T:C:1")
    await collect(agent, "question two", thread_id="T:C:2")
    assert "question one" not in [m.content for m in model.seen[1]]


async def test_falls_back_to_the_next_provider():
    primary = ScriptedModel(script=[RuntimeError("429 Too Many Requests")])
    fallback = ScriptedModel(script=[AIMessage("from NIM")])
    events = await collect(MeetingAgent(FakeHub(), primary, fallbacks=[fallback]), "hi")
    assert text_of(events) == "from NIM"


async def test_step_limit_ends_politely():
    hub = FakeHub({"ask_meetings": {"answer": "?", "sources": []}})
    model = ScriptedModel(script=[call("ask_meetings", id=f"c{i}") for i in range(5)])
    events = await collect(MeetingAgent(hub, model, max_steps=2), "loop")
    assert text_of(events).endswith(STEP_LIMIT_REPLY)
    assert len(hub.calls) == 2


async def test_empty_answer_gets_a_fallback_reply():
    model = ScriptedModel(script=[AIMessage("")])
    assert text_of(await collect(MeetingAgent(FakeHub(), model), "hm")) == NO_ANSWER_REPLY


async def test_run_joins_the_stream():
    hub = FakeHub({"get_latest_meeting": {"title": "Eng sync"}})
    model = ScriptedModel(script=[call("get_latest_meeting"), AIMessage("It was Eng sync.")])
    reply = await MeetingAgent(hub, model).run("last meeting?", thread_id="T:C:9")
    assert reply.text == "It was Eng sync." and reply.tools_used == ["get_latest_meeting"]


@pytest.mark.parametrize("size", [10, 10_000])
async def test_long_tool_results_are_truncated(size):
    hub = FakeHub({"get_latest_meeting": {"transcript": "x" * size}})
    model = ScriptedModel(script=[call("get_latest_meeting"), AIMessage("ok")])
    await collect(MeetingAgent(hub, model, max_result_chars=500), "q")
    content = model.seen[1][-1].content
    assert (
        (len(content) < 600 and "truncated" in content)
        if size > 500
        else "truncated" not in content
    )
