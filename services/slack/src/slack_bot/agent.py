"""LangGraph agent that answers Slack questions by calling the meeting hub's MCP tools."""

import logging
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from langchain.agents import create_agent
from langchain.agents.middleware import (
    AgentMiddleware,
    ClearToolUsesEdit,
    ContextEditingMiddleware,
    ModelCallLimitMiddleware,
    ModelFallbackMiddleware,
)
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver

from meeting_common.observability import run_config
from slack_bot.hub import HubClient
from slack_bot.mcp_tools import DEFAULT_MAX_RESULT_CHARS, to_langchain_tools

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are Meeting Hub, a Slack assistant for a team's meetings. Today is {today} ({weekday}).
Use the tools to look things up; never invent meeting content. Prefer `ask_meetings` for questions
and `get_latest_meeting` for "last meeting" requests. Earlier messages are this Slack thread's
conversation with you; use them to resolve follow-ups like "who owns that?".
Dates: always write due dates as YYYY-MM-DD, exactly as the tools return them (you may add the
weekday in brackets), never a weekday or a relative phrase alone.
Never work out a date yourself from words like "next Wednesday"; if you need one, read the meeting's
action items (`get_meeting` or `get_latest_meeting`), which carry the resolved dates.
Only call `create_jira_tasks` without dry_run when the user explicitly asks to create Jira tickets or
tasks. Any question about Jira tickets (what they would be, a preview, whether they exist) must call
`create_jira_tasks` with dry_run=true; the preview also shows tickets that already exist. Never
answer a Jira question from the meeting notes alone.
When the user names a meeting, pass it to `create_jira_tasks` as `meeting_title` (or its
`meeting_id` if you have it): with neither, the tool uses the LATEST meeting, which is only right
when the user means the latest one. The result's message starts with the meeting's title; check it
is the meeting the user asked about.
Reply in concise Markdown (bold, bullet lists, links)."""

STEP_LIMIT_REPLY = "Sorry, that took too many steps. Could you ask a more specific question?"
NO_ANSWER_REPLY = "I don't have an answer for that."

# Task-card titles shown while each tool runs. Tools not listed use the hub's own tool title.
TOOL_TITLES = {
    "ask_meetings": "Searching meetings",
    "search_meetings": "Searching meetings",
    "get_latest_meeting": "Reading the latest meeting",
    "list_meetings": "Looking through meetings",
    "get_meeting": "Reading the meeting",
    "create_jira_tasks": "Talking to Jira",
    "ingest_meeting": "Saving the meeting",
}

# Older tool results in a thread are replaced by a placeholder once the context grows past this
# (approximate tokens), so long threads stay inside Groq's free-tier 8K tokens per minute.
CONTEXT_TRIGGER_TOKENS = 3_000


@dataclass(frozen=True)
class ToolStarted:
    """A tool is about to run. `id` is unique within one answer."""

    id: str
    tool: str
    title: str


@dataclass(frozen=True)
class ToolFinished:
    id: str
    tool: str
    title: str
    ok: bool


@dataclass(frozen=True)
class TextDelta:
    """A piece of the answer, in order."""

    text: str


AgentEvent = ToolStarted | ToolFinished | TextDelta


@dataclass
class AgentReply:
    text: str
    tools_used: list[str] = field(default_factory=list)


class MeetingAgent:
    """`create_agent` over the hub's tools, with provider fallback and per-thread memory.

    Memory is a LangGraph checkpointer keyed by the Slack thread, so a follow-up sees the earlier
    questions, tool results and answers of that thread without reading Slack history.
    """

    def __init__(
        self,
        hub: HubClient,
        model: BaseChatModel,
        *,
        fallbacks: Sequence[BaseChatModel] = (),
        checkpointer: BaseCheckpointSaver | None = None,
        max_steps: int = 6,
        max_result_chars: int = DEFAULT_MAX_RESULT_CHARS,
    ) -> None:
        self._hub = hub
        self._model = model
        self._fallbacks = list(fallbacks)
        self._checkpointer = checkpointer or InMemorySaver()
        self._max_steps = max_steps
        self._max_result_chars = max_result_chars

    def _middleware(self) -> list[AgentMiddleware]:
        middleware: list[AgentMiddleware] = [
            ModelCallLimitMiddleware(run_limit=self._max_steps, exit_behavior="end"),
            ContextEditingMiddleware(
                edits=[ClearToolUsesEdit(trigger=CONTEXT_TRIGGER_TOKENS, keep=2)]
            ),
        ]
        if self._fallbacks:
            middleware.append(ModelFallbackMiddleware(*self._fallbacks))
        return middleware

    async def stream(self, question: str, *, thread_id: str) -> AsyncIterator[AgentEvent]:
        """Answer `question` in the conversation `thread_id`, yielding ToolStarted/ToolFinished
        around tool calls and the answer as TextDeltas."""
        async with self._hub.connect() as session:
            # Destructive tools (delete_meeting) are for MCP clients that confirm with the user;
            # a chat agent could misread a message and delete data, so it never gets them.
            hub_tools = [
                t
                for t in await session.list_tools()
                if not (t.annotations and t.annotations.destructive_hint)
            ]
            titles = {t.name: TOOL_TITLES.get(t.name) or t.title or "Working" for t in hub_tools}
            agent = create_agent(
                self._model,
                to_langchain_tools(session, hub_tools, max_chars=self._max_result_chars),
                system_prompt=SYSTEM_PROMPT.format(
                    today=date.today().isoformat(), weekday=date.today().strftime("%A")
                ),
                middleware=self._middleware(),
                checkpointer=self._checkpointer,
                name="meeting_agent",
            )
            config = run_config("slack_answer", thread_id=thread_id)
            config["configurable"] = {"thread_id": thread_id}

            answered = False
            started: dict[str, ToolStarted] = {}
            async for mode, data in agent.astream(
                {"messages": [HumanMessage(question)]},
                config=config,
                stream_mode=["messages", "updates"],
            ):
                if mode == "messages":
                    chunk, metadata = data
                    # Streaming models send AIMessageChunks; others one whole AIMessage.
                    if (
                        isinstance(chunk, AIMessage)
                        and metadata.get("langgraph_node") == "model"
                        and isinstance(chunk.content, str)
                        and chunk.content
                    ):
                        answered = True
                        yield TextDelta(chunk.content)
                    continue

                for node, update in data.items():
                    if node.startswith("ModelCallLimitMiddleware") and _messages(update):
                        # The limit was hit: it ends the run with its own message; use ours.
                        yield TextDelta(STEP_LIMIT_REPLY)
                        return
                    for message in _messages(update):
                        if isinstance(message, AIMessage):
                            for call in message.tool_calls:
                                event = ToolStarted(
                                    call["id"] or f"tool-{len(started) + 1}",
                                    call["name"],
                                    titles.get(call["name"], "Working"),
                                )
                                started[event.id] = event
                                yield event
                        elif isinstance(message, ToolMessage):
                            begun = started.get(message.tool_call_id)
                            name = begun.tool if begun else (message.name or "")
                            yield ToolFinished(
                                message.tool_call_id,
                                name,
                                begun.title if begun else titles.get(name, "Working"),
                                ok=message.status != "error",
                            )

            if not answered:
                yield TextDelta(NO_ANSWER_REPLY)

    async def run(self, question: str, *, thread_id: str) -> AgentReply:
        """Non-streaming convenience wrapper around `stream`."""
        text, tools = [], []
        async for event in self.stream(question, thread_id=thread_id):
            if isinstance(event, TextDelta):
                text.append(event.text)
            elif isinstance(event, ToolStarted):
                tools.append(event.tool)
        return AgentReply("".join(text).strip(), tools)


def _messages(update: Any) -> list[Any]:
    if isinstance(update, dict):
        messages = update.get("messages") or []
        return messages if isinstance(messages, list) else [messages]
    return []
