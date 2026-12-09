import pytest
from langchain_core.runnables import RunnableWithFallbacks
from langchain_groq import ChatGroq
from langchain_openai import ChatOpenAI
from pydantic import BaseModel

from meeting_common import llm
from meeting_common.llm import LLMSettings, NoLLMConfiguredError


def settings(**values) -> LLMSettings:
    return LLMSettings(_env_file=None, **values)


class Item(BaseModel):
    summary: str


def test_groq_first_then_nim_with_its_own_model():
    groq, nim = llm.chat_models(
        settings(groq_api_key="g", nvidia_api_key="n"), "openai/gpt-oss-20b"
    )
    assert isinstance(groq, ChatGroq) and groq.model_name == "openai/gpt-oss-20b"
    assert isinstance(nim, ChatOpenAI) and nim.model_name == "nvidia/nemotron-3-ultra-550b-a55b"
    assert nim.openai_api_base == llm.NIM_BASE_URL


def test_groq_hands_over_quickly_when_nim_is_there():
    both = llm.chat_models(settings(groq_api_key="g", nvidia_api_key="n", llm_max_attempts=6), "m")
    assert both[0].max_retries == llm.GROQ_RETRIES_WITH_FALLBACK
    assert both[1].max_retries == 5
    [alone] = llm.chat_models(settings(groq_api_key="g", llm_max_attempts=6), "m")
    assert alone.max_retries == 5


def test_nim_alone_works():
    [only] = llm.chat_models(settings(nvidia_api_key="n"), "openai/gpt-oss-20b")
    assert isinstance(only, ChatOpenAI)


def test_no_keys_is_a_clear_error():
    with pytest.raises(NoLLMConfiguredError, match="GROQ_API_KEY"):
        llm.chat_models(settings(), "m")


def test_chat_wraps_fallbacks_only_when_there_is_a_second_provider():
    assert isinstance(
        llm.chat(settings(groq_api_key="g", nvidia_api_key="n"), "m"), RunnableWithFallbacks
    )
    assert isinstance(llm.chat(settings(groq_api_key="g"), "m"), ChatGroq)


def test_structured_output_falls_back_too():
    runnable = llm.structured(settings(groq_api_key="g", nvidia_api_key="n"), "m", Item)
    assert isinstance(runnable, RunnableWithFallbacks)
    assert len(runnable.fallbacks) == 1
