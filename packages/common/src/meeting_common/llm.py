"""Chat models for every service: Groq first, NVIDIA NIM as the automatic fallback.

Both providers are free tiers with rate limits, so every model retries 429/5xx with exponential
backoff (the SDKs honour ``retry-after``). Groq gives up quickly when NIM is configured, so a busy
Groq minute falls through to NIM instead of keeping a user waiting; NIM retries longer because its
429s are common and don't count against the daily quota.
"""

from __future__ import annotations

from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import Runnable
from langchain_groq import ChatGroq
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field, SecretStr
from pydantic_settings import BaseSettings

NIM_BASE_URL = "https://integrate.api.nvidia.com/v1"
# Retries on Groq when NIM can take over; without NIM, Groq gets the full budget.
GROQ_RETRIES_WITH_FALLBACK = 1


class NoLLMConfiguredError(RuntimeError):
    """Neither GROQ_API_KEY nor NVIDIA_API_KEY is set."""


class LLMSettings(BaseSettings):
    """LLM and tracing settings shared by every service. Each service's ``Settings`` extends it."""

    groq_api_key: SecretStr | None = None
    nvidia_api_key: SecretStr | None = None
    chat_model: str = "openai/gpt-oss-120b"  # agent + answers
    extract_model: str = "openai/gpt-oss-20b"  # structured extraction
    # On NVIDIA NIM. NIM retires models (gpt-oss-120b went on 2026-09-03): a 410 means pick a new one
    # from https://build.nvidia.com/models that supports tool calling.
    fallback_chat_model: str = "nvidia/nemotron-3-ultra-550b-a55b"
    llm_max_attempts: int = Field(6, ge=1, le=20)  # per provider, on 429/5xx
    llm_timeout_seconds: float = Field(90, gt=0)

    # Tracing; each one is on only when its keys are set. See meeting_common.observability.
    langsmith_tracing: bool = False
    langsmith_api_key: SecretStr | None = None
    langsmith_project: str = "meeting-hub-poc"
    langsmith_endpoint: str | None = None
    langfuse_public_key: str | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_base_url: str = "https://cloud.langfuse.com"


def chat_models(
    settings: LLMSettings, model: str, *, temperature: float | None = None
) -> list[BaseChatModel]:
    """The configured providers in fallback order: Groq (``model``), then NIM."""
    retries = settings.llm_max_attempts - 1
    sampling: dict[str, Any] = {} if temperature is None else {"temperature": temperature}
    models: list[BaseChatModel] = []
    if settings.groq_api_key:
        models.append(
            ChatGroq(
                model=model,
                api_key=settings.groq_api_key,
                **sampling,
                reasoning_effort="low",  # gpt-oss: fast, and our tasks are grounded
                max_retries=GROQ_RETRIES_WITH_FALLBACK if settings.nvidia_api_key else retries,
                timeout=settings.llm_timeout_seconds,
            )
        )
    if settings.nvidia_api_key:
        # NIM speaks the OpenAI API; the OpenAI SDK gives typed errors and backoff retries.
        models.append(
            ChatOpenAI(
                model=settings.fallback_chat_model,
                base_url=NIM_BASE_URL,
                api_key=settings.nvidia_api_key,
                **sampling,
                max_retries=retries,
                timeout=settings.llm_timeout_seconds,
            )
        )
    if not models:
        raise NoLLMConfiguredError("Set GROQ_API_KEY and/or NVIDIA_API_KEY in .env.")
    return models


def chat(settings: LLMSettings, model: str, *, temperature: float | None = None) -> Runnable:
    """A chat model that falls back to the next provider if one fails."""
    first, *rest = chat_models(settings, model, temperature=temperature)
    return first.with_fallbacks(rest) if rest else first


def structured(settings: LLMSettings, model: str, schema: type[BaseModel]) -> Runnable:
    """A runnable returning ``schema`` instances, with provider fallback.

    Groq gets JSON-schema structured output (constrained decoding on gpt-oss). NIM gets tool
    calling, which every NIM chat model supports.
    """
    runnables: list[Runnable[Any, Any]] = [
        m.with_structured_output(
            schema, method="json_schema" if isinstance(m, ChatGroq) else "function_calling"
        )
        for m in chat_models(settings, model, temperature=0)
    ]
    first, *rest = runnables
    return first.with_fallbacks(rest) if rest else first
