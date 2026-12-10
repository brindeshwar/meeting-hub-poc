"""LangChainLLM with fake models: prompts, budgets, errors and retries, no network."""

from datetime import date

import httpx
import pytest
from langchain_core.embeddings import Embeddings
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from meeting_hub.config import Settings
from meeting_hub.llm import (
    LangChainLLM,
    LLMError,
    document_text,
    excerpts_within,
    insight_dates,
)
from meeting_hub.models import ActionItem, MeetingInsights, SearchHit


class FakeEmbeddings(Embeddings):
    def __init__(self, dims: int = 1024, fail_times: int = 0, status: int = 429) -> None:
        self.dims, self.fail_times, self.status = dims, fail_times, status
        self.calls: list[list[str]] = []

    def embed_documents(self, texts):  # pragma: no cover - async path is used
        raise NotImplementedError

    def embed_query(self, text):  # pragma: no cover
        raise NotImplementedError

    async def aembed_documents(self, texts):
        self.calls.append(texts)
        if self.fail_times:
            self.fail_times -= 1
            request = httpx.Request("POST", "https://api.cloudflare.com")
            response = httpx.Response(self.status, request=request, headers={"retry-after": "0"})
            raise httpx.HTTPStatusError("busy", request=request, response=response)
        return [[0.1] * self.dims for _ in texts]


def settings(**overrides) -> Settings:
    return Settings(_env_file=None, llm_max_attempts=3, **overrides)


def hit(i: int, text: str = "x" * 100) -> SearchHit:
    return SearchHit(
        meeting_id="m", meeting_title=f"Meeting {i}", chunk_index=i, text=text, speakers=[], score=1
    )


def make_llm(*, extract=None, answer=None, embeddings=None, **overrides) -> LangChainLLM:
    return LangChainLLM(
        settings(**overrides),
        extract=extract or RunnableLambda(lambda _: MeetingInsights(summary="s")),
        answer=answer or GenericFakeChatModel(messages=iter([AIMessage("an answer")])),
        embeddings=embeddings or FakeEmbeddings(),
    )


def test_document_text_puts_the_title_first():
    assert document_text("Eng sync", "Eve: hi") == "Eng sync\nEve: hi"
    assert document_text("", "x") == "x"


def test_insight_dates_resolve_against_the_meeting_day():
    dates = insight_dates(date(2026, 12, 9))  # a Wednesday
    assert dates["weekday"] == "Wednesday"
    assert dates["friday"] == "2026-12-11"
    assert dates["next_monday"] == "2026-12-14"


def test_excerpts_stay_within_the_budget_but_always_include_the_best_hit():
    text = excerpts_within([hit(1), hit(2), hit(3)], budget=250)
    assert "[1] Meeting: Meeting 1" in text and "[2]" in text and "[3]" not in text
    assert excerpts_within([hit(1, "y" * 500)], budget=100).startswith("[1]")


async def test_extract_passes_the_dates_and_transcript_to_the_prompt():
    seen = {}

    def fake_model(prompt_value):
        seen["text"] = prompt_value.to_string()
        return MeetingInsights(summary="ok", action_items=[ActionItem(summary="Ship it")])

    llm = make_llm(extract=RunnableLambda(fake_model))
    insights = await llm.extract_insights("Eve: I'll ship it Friday", date(2026, 12, 9))
    assert insights.action_items[0].summary == "Ship it"
    assert "2026-12-11" in seen["text"] and "Eve: I'll ship it Friday" in seen["text"]


async def test_extract_errors_become_llm_errors():
    def boom(_):
        raise RuntimeError("rate limited")

    with pytest.raises(LLMError, match="rate limited"):
        await make_llm(extract=RunnableLambda(boom)).extract_insights("t", date(2026, 1, 1))


async def test_answer_uses_the_chat_model():
    assert await make_llm().answer("who?", [hit(1)]) == "an answer"


async def test_embeddings_retry_on_429_then_succeed():
    embeddings = FakeEmbeddings(fail_times=2)
    vectors = await make_llm(embeddings=embeddings).embed_documents([("T", "a"), ("T", "b")])
    assert len(vectors) == 2 and len(embeddings.calls) == 3
    assert embeddings.calls[0] == ["T\na", "T\nb"]


async def test_embeddings_do_not_retry_client_errors():
    embeddings = FakeEmbeddings(fail_times=1, status=401)
    with pytest.raises(LLMError, match="Embedding request failed"):
        await make_llm(embeddings=embeddings).embed_query("q")
    assert len(embeddings.calls) == 1


async def test_dimension_mismatch_is_reported():
    with pytest.raises(LLMError, match="EMBEDDING_DIMENSIONS is 1024"):
        await make_llm(embeddings=FakeEmbeddings(dims=768)).embed_query("q")


def test_missing_cloudflare_credentials_are_explained():
    from meeting_common.llm import NoLLMConfiguredError

    with pytest.raises(NoLLMConfiguredError, match="CLOUDFLARE_ACCOUNT_ID"):
        LangChainLLM(
            settings(),
            extract=RunnableLambda(lambda _: None),
            answer=GenericFakeChatModel(messages=iter([])),
        )


def test_due_phrase_is_internal_and_not_serialized():
    from meeting_hub.models import ActionItem

    item = ActionItem(summary="Send slides", due_date="2026-12-11", due_phrase="by Friday")
    assert "due_phrase" not in item.model_dump()
    assert "due_phrase" in ActionItem.model_json_schema()["properties"]  # the model still fills it


def test_answers_must_give_due_dates_as_dates():
    # Regression: an answer said "due Thursday" although the stored date was 2026-12-10.
    from meeting_hub.llm import ANSWER_PROMPT

    assert "YYYY-MM-DD" in ANSWER_PROMPT and "never a weekday" in ANSWER_PROMPT
