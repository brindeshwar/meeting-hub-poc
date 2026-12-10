import logging
from datetime import date
from typing import Protocol

from langchain_cloudflare import CloudflareWorkersAIEmbeddings
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable

from meeting_common import llm as providers
from meeting_common.dates import DEADLINE_RULES, apply_deadline_phrases, deadline_context
from meeting_common.observability import run_config
from meeting_common.retry import retry_async
from meeting_hub.config import Settings
from meeting_hub.models import MeetingInsights, SearchHit

logger = logging.getLogger(__name__)

# Cloudflare's embedding endpoint takes up to 100 inputs; smaller batches keep requests quick.
_EMBED_BATCH = 50


class LLMError(RuntimeError):
    """The language model call failed or returned something unusable."""


class LLM(Protocol):
    async def embed_documents(self, docs: list[tuple[str, str]]) -> list[list[float]]:
        """Embed (title, text) pairs for storage."""
        ...

    async def embed_query(self, query: str) -> list[float]: ...

    async def extract_insights(self, transcript: str, meeting_date: date) -> MeetingInsights: ...

    async def answer(self, question: str, hits: list[SearchHit], notes: str = "") -> str:
        """``notes``: the matched meetings' action items with their resolved due dates."""
        ...


def document_text(title: str, text: str) -> str:
    # bge-m3 needs no task prefix; the title gives a chunk its context.
    return f"{title}\n{text}" if title else text


INSIGHTS_PROMPT = (
    """You turn meeting transcripts into structured notes.

"""
    + DEADLINE_RULES
    + """
Assignee: the person who committed to the task. When a speaker commits themselves ("Julia: I'll post
the job ads"), that speaker is the assignee; when someone is asked and agrees ("Eve, can you own it?"
/ "Eve: Sure"), it is the person asked. Use null only when nobody took the task on.
Only include a due date when the transcript states one; otherwise use null.
List EVERY commitment: each "I'll ..." or accepted request is its own action item, even when several
people commit in a row or a line also contains a decision. Do not merge or skip any.
Action items must be concrete tasks someone committed to, not general discussion.
User stories should capture product needs that came up; return an empty list if there were none."""
)

ANSWER_PROMPT = """You answer questions about past meetings using only the excerpts provided.
If the excerpts do not contain the answer, say you could not find it in the meeting notes.
Mention which meeting (by title) an answer comes from. Be concise.
For owners and due dates, use the "Action items" notes when given: their dates are already resolved,
so quote them exactly and never work a date out from words like "by Friday" in the excerpts.
Always write each due date as YYYY-MM-DD (you may add the weekday in brackets), never a weekday or a
relative phrase alone. When the answer names an owner of an action item, give that item's due date
too, if it has one."""


insight_dates = deadline_context  # kept for callers and tests


def excerpts_within(hits: list[SearchHit], budget: int) -> str:
    """Numbered excerpts, best first, stopping before the character budget is exceeded."""
    parts: list[str] = []
    used = 0
    for i, hit in enumerate(hits, 1):
        part = f"[{i}] Meeting: {hit.meeting_title}\n{hit.text}"
        if parts and used + len(part) > budget:
            break
        parts.append(part[:budget])
        used += len(part)
    return "\n\n".join(parts)


class LangChainLLM:
    """Extraction and answers on Groq (NIM fallback); embeddings on Cloudflare Workers AI."""

    def __init__(
        self,
        settings: Settings,
        *,
        extract: Runnable | None = None,
        answer: Runnable | None = None,
        embeddings: CloudflareWorkersAIEmbeddings | None = None,
    ) -> None:
        self._dimensions = settings.embedding_dimensions
        self._attempts = settings.llm_max_attempts
        self._context_chars = settings.answer_context_chars
        insights_prompt = ChatPromptTemplate.from_messages(
            [("system", INSIGHTS_PROMPT), ("human", "Transcript:\n{transcript}")]
        )
        answer_prompt = ChatPromptTemplate.from_messages(
            [
                ("system", ANSWER_PROMPT),
                ("human", "{notes}Excerpts:\n{excerpts}\n\nQuestion: {question}"),
            ]
        )
        self._extract = insights_prompt | (
            extract
            if extract is not None
            else providers.structured(settings, settings.extract_model, MeetingInsights)
        )
        self._answer = (
            answer_prompt
            | (
                answer
                if answer is not None
                else providers.chat(settings, settings.chat_model, temperature=0.2)
            )
            | StrOutputParser()
        )
        self._embeddings = (
            embeddings if embeddings is not None else _cloudflare_embeddings(settings)
        )

    async def embed_documents(self, docs: list[tuple[str, str]]) -> list[list[float]]:
        texts = [document_text(title, text) for title, text in docs]
        vectors: list[list[float]] = []
        for start in range(0, len(texts), _EMBED_BATCH):
            batch = texts[start : start + _EMBED_BATCH]
            vectors.extend(await self._embed(batch))
        return vectors

    async def embed_query(self, query: str) -> list[float]:
        [vector] = await self._embed([query])
        return vector

    async def _embed(self, texts: list[str]) -> list[list[float]]:
        try:
            vectors = await retry_async(
                lambda: self._embeddings.aembed_documents(texts), attempts=self._attempts
            )
        except Exception as exc:
            raise LLMError(f"Embedding request failed: {exc}") from exc
        if len(vectors) != len(texts):
            raise LLMError(f"Expected {len(texts)} embeddings, got {len(vectors)}")
        if vectors and len(vectors[0]) != self._dimensions:
            raise LLMError(
                f"The embedding model returned {len(vectors[0])} dimensions, but "
                f"EMBEDDING_DIMENSIONS is {self._dimensions}. They must match the vector index."
            )
        return vectors

    async def extract_insights(self, transcript: str, meeting_date: date) -> MeetingInsights:
        try:
            result = await self._extract.ainvoke(
                {"transcript": transcript, **insight_dates(meeting_date)},
                config=run_config("extract_insights"),
            )
        except Exception as exc:
            raise LLMError(f"Could not extract meeting insights: {exc}") from exc
        if not isinstance(result, MeetingInsights):
            raise LLMError("The model did not return meeting insights")
        apply_deadline_phrases(result.action_items, meeting_date)
        return result

    async def answer(self, question: str, hits: list[SearchHit], notes: str = "") -> str:
        try:
            text = await self._answer.ainvoke(
                {
                    "question": question,
                    "excerpts": excerpts_within(hits, self._context_chars),
                    "notes": f"{notes}\n\n" if notes else "",
                },
                config=run_config("answer_question"),
            )
        except Exception as exc:
            raise LLMError(f"Answer generation failed: {exc}") from exc
        if not text.strip():
            raise LLMError("The model returned an empty answer")
        return text.strip()


def _cloudflare_embeddings(settings: Settings) -> CloudflareWorkersAIEmbeddings:
    if not (settings.cloudflare_account_id and settings.cloudflare_api_token):
        raise providers.NoLLMConfiguredError(
            "Set CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN in .env for embeddings."
        )
    return CloudflareWorkersAIEmbeddings(
        account_id=settings.cloudflare_account_id,
        api_token=settings.cloudflare_api_token.get_secret_value(),
        model_name=settings.embed_model,
        batch_size=_EMBED_BATCH,
    )
