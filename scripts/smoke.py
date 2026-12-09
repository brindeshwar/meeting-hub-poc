"""Check every account in .env with one read-only call each. Prints no secrets.

    uv run python scripts/smoke.py            # everything that has a value in .env
    uv run python scripts/smoke.py groq jira  # only some

Nothing is created or changed anywhere: a tiny chat completion, one embedding, a
Postgres version check, Jira's /myself and the project, and Slack's auth.test.
"""

import sys
import time
from collections.abc import Awaitable, Callable

import httpx

from jira_service.config import Settings as JiraSettings
from meeting_common.aio import run
from meeting_common.llm import NIM_BASE_URL
from meeting_hub.config import Settings as HubSettings
from slack_bot.config import Settings as SlackSettings

PING = [{"role": "user", "content": "Reply with the single word: pong"}]


def _hub() -> HubSettings:
    return HubSettings()


async def groq() -> str:
    from langchain_groq import ChatGroq

    s = _hub()
    if not s.groq_api_key:
        raise SkipCheck("GROQ_API_KEY is empty")
    for model in dict.fromkeys([s.chat_model, s.extract_model]):
        reply = await ChatGroq(model=model, api_key=s.groq_api_key, max_retries=2).ainvoke(PING)
        if "pong" not in str(reply.content).lower():
            raise RuntimeError(f"{model} answered {reply.content!r}")
    return f"{s.chat_model} and {s.extract_model} answer"


async def nvidia() -> str:
    from langchain_openai import ChatOpenAI

    s = _hub()
    if not s.nvidia_api_key:
        raise SkipCheck("NVIDIA_API_KEY is empty")
    model = ChatOpenAI(
        model=s.fallback_chat_model, base_url=NIM_BASE_URL, api_key=s.nvidia_api_key, max_retries=6
    )
    reply = await model.ainvoke(PING)
    return f"{s.fallback_chat_model} answers ({str(reply.content).strip()[:20]!r})"


async def cloudflare() -> str:
    from meeting_hub.llm import _cloudflare_embeddings

    s = _hub()
    if not (s.cloudflare_account_id and s.cloudflare_api_token):
        raise SkipCheck("CLOUDFLARE_ACCOUNT_ID / CLOUDFLARE_API_TOKEN are empty")
    [vector] = await _cloudflare_embeddings(s).aembed_documents(["meeting hub smoke test"])
    if len(vector) != s.embedding_dimensions:
        raise RuntimeError(
            f"got {len(vector)} dims, EMBEDDING_DIMENSIONS is {s.embedding_dimensions}"
        )
    return f"{s.embed_model} returns {len(vector)} dims"


async def postgres() -> str:
    import psycopg

    s = HubSettings()
    if not s.database_url:
        raise SkipCheck("DATABASE_URL is empty (meetings and bot memory stay in memory)")
    url = s.database_url.get_secret_value()
    async with await psycopg.AsyncConnection.connect(url, connect_timeout=15) as conn:
        version = (await (await conn.execute("SHOW server_version")).fetchone())[0]
        row = await (
            await conn.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
        ).fetchone()
    vector = f"pgvector {row[0]}" if row else "pgvector not enabled yet (the hub enables it)"
    return f"Postgres {version}; {vector}"


async def jira() -> str:
    try:
        s = JiraSettings()
    except Exception as exc:
        raise SkipCheck(f"Jira settings incomplete ({type(exc).__name__})") from None
    auth = (s.jira_email, s.jira_api_token.get_secret_value())
    async with httpx.AsyncClient(base_url=s.jira_url.rstrip("/"), auth=auth, timeout=20) as client:
        me = await client.get("/rest/api/3/myself")
        me.raise_for_status()
        project = await client.get(f"/rest/api/3/project/{s.jira_project_key}")
        if project.status_code == 404:
            raise RuntimeError(f"logged in, but project {s.jira_project_key} was not found")
        project.raise_for_status()
    return f"logged in as {me.json().get('displayName')}; project {s.jira_project_key} found"


async def slack() -> str:
    from slack_sdk.web.async_client import AsyncWebClient

    try:
        s = SlackSettings()
    except Exception as exc:
        raise SkipCheck(f"Slack settings incomplete: {exc.__class__.__name__}") from None
    if not s.slack_bot_token:
        raise SkipCheck("SLACK_BOT_TOKEN is empty")
    result = await AsyncWebClient(token=s.slack_bot_token.get_secret_value()).auth_test()
    app_token = "app token set" if s.slack_app_token else "SLACK_APP_TOKEN missing (Socket Mode)"
    return f"bot @{result['user']} in workspace {result['team']}; {app_token}"


class SkipCheck(Exception):
    pass


CHECKS: dict[str, Callable[[], Awaitable[str]]] = {
    "groq": groq,
    "nvidia": nvidia,
    "cloudflare": cloudflare,
    "postgres": postgres,
    "jira": jira,
    "slack": slack,
}


async def main(names: list[str]) -> int:
    failed = 0
    for name in names:
        started = time.perf_counter()
        try:
            detail = await CHECKS[name]()
            mark = "ok  "
        except SkipCheck as exc:
            detail, mark = str(exc), "skip"
        except Exception as exc:
            detail, mark = f"{type(exc).__name__}: {exc}"[:300], "FAIL"
            failed += 1
        print(f"[{mark}] {name:<10} {detail}  ({time.perf_counter() - started:.1f}s)")
    return failed


if __name__ == "__main__":
    chosen = sys.argv[1:] or list(CHECKS)
    unknown = [n for n in chosen if n not in CHECKS]
    if unknown:
        sys.exit(f"unknown check(s): {', '.join(unknown)}; choose from {', '.join(CHECKS)}")
    sys.exit(1 if run(main(chosen)) else 0)
