import os

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, MessagesState, StateGraph

from slack_bot.app import build_checkpointer
from slack_bot.config import Settings

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")


def _settings(**overrides) -> Settings:
    return Settings(
        _env_file=None, slack_bot_token="xoxb-test", slack_app_token="xapp-test", **overrides
    )


def _echo_graph(checkpointer):
    def reply(state: MessagesState):
        return {"messages": [AIMessage(f"seen {len(state['messages'])}")]}

    builder = StateGraph(MessagesState)
    builder.add_node("reply", reply)
    builder.add_edge(START, "reply")
    builder.add_edge("reply", END)
    return builder.compile(checkpointer=checkpointer)


def test_without_database_memory_is_in_process():
    assert isinstance(build_checkpointer(_settings()), InMemorySaver)


@pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL not set")
async def test_postgres_memory_keeps_a_thread_across_restarts():
    config = {"configurable": {"thread_id": f"T:C:{os.getpid()}"}}
    first = build_checkpointer(_settings(database_url=TEST_DATABASE_URL))
    await _echo_graph(first).ainvoke({"messages": [HumanMessage("hi")]}, config)
    await first.conn.close()

    second = build_checkpointer(_settings(database_url=TEST_DATABASE_URL))
    out = await _echo_graph(second).ainvoke({"messages": [HumanMessage("again")]}, config)
    await second.conn.close()

    assert out["messages"][-1].content == "seen 3"  # hi, seen 1, again


@pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL not set")
def test_postgres_memory_must_be_built_inside_the_event_loop():
    # Regression: main() used to build the app before starting the loop, which crashed at start-up.
    # run_socket_mode / the uvicorn factory build it inside the loop instead.
    with pytest.raises(RuntimeError, match="no running event loop"):
        build_checkpointer(_settings(database_url=TEST_DATABASE_URL))
