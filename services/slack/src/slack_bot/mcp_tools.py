"""The hub's MCP tools as LangChain tools.

`langchain-mcp-adapters` would do this, but every release requires `mcp<2` and we're on the 2.x SDK,
so this small bridge does the same job on top of our `HubSession`.
"""

import json
import logging
from typing import Any

from langchain_core.tools import StructuredTool, ToolException
from mcp.types import Tool

from slack_bot.hub import HubError, HubSession

logger = logging.getLogger(__name__)

# Tool results go back into the model's context. Groq's free tier allows 8K tokens a minute, so a
# huge result (a full meeting, many hits) is cut down; the model can ask a narrower question.
DEFAULT_MAX_RESULT_CHARS = 6_000


def result_text(result: Any, max_chars: int) -> str:
    text = (
        result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, default=str)
    )
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + f"\n…[truncated {len(text) - max_chars} characters]"


def to_langchain_tool(
    session: HubSession, tool: Tool, *, max_chars: int = DEFAULT_MAX_RESULT_CHARS
) -> StructuredTool:
    async def call(**arguments: Any) -> str:
        logger.info("Agent calling %s(%s)", tool.name, json.dumps(arguments)[:200])
        try:
            result = await session.call(tool.name, arguments)
        except HubError as exc:
            # Shown to the model as an error result, so it can explain it or try something else.
            raise ToolException(str(exc)) from exc
        return result_text(result, max_chars)

    return StructuredTool(
        name=tool.name,
        description=tool.description or tool.title or tool.name,
        args_schema=tool.input_schema,  # the hub's JSON schema, passed to the model as-is
        coroutine=call,
        handle_tool_error=True,
        metadata={"title": tool.title},
    )


def to_langchain_tools(
    session: HubSession, tools: list[Tool], *, max_chars: int = DEFAULT_MAX_RESULT_CHARS
) -> list[StructuredTool]:
    return [to_langchain_tool(session, tool, max_chars=max_chars) for tool in tools]
