"""Optional tracing to LangSmith and/or Langfuse.

Both are off unless their keys are set, and both can be on at once. Call ``setup_tracing`` once at
startup, then pass ``run_config(...)`` to every chain or graph call.
"""

from __future__ import annotations

import logging
import os
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.runnables import RunnableConfig

from meeting_common.llm import LLMSettings

logger = logging.getLogger(__name__)

_callbacks: list[BaseCallbackHandler] = []
_service = "meeting-hub-poc"


def setup_tracing(settings: LLMSettings, service: str) -> list[str]:
    """Turn on the tracers whose keys are set. Returns the names of the enabled ones."""
    global _service
    _service = service
    _callbacks.clear()
    enabled: list[str] = []

    # LangSmith is configured through the environment; LangChain picks it up on every call.
    if settings.langsmith_tracing and settings.langsmith_api_key:
        os.environ["LANGSMITH_TRACING"] = "true"
        os.environ["LANGSMITH_API_KEY"] = settings.langsmith_api_key.get_secret_value()
        os.environ["LANGSMITH_PROJECT"] = settings.langsmith_project
        if settings.langsmith_endpoint:
            os.environ["LANGSMITH_ENDPOINT"] = settings.langsmith_endpoint
        enabled.append("langsmith")
    else:
        os.environ["LANGSMITH_TRACING"] = "false"

    if settings.langfuse_public_key and settings.langfuse_secret_key:
        from langfuse import Langfuse
        from langfuse.langchain import CallbackHandler

        Langfuse(
            public_key=settings.langfuse_public_key,
            secret_key=settings.langfuse_secret_key.get_secret_value(),
            base_url=settings.langfuse_base_url,
        )
        _callbacks.append(CallbackHandler(public_key=settings.langfuse_public_key))
        enabled.append("langfuse")

    logger.info("Tracing: %s", ", ".join(enabled) or "off")
    return enabled


def run_config(name: str, *, tags: list[str] | None = None, **metadata: Any) -> RunnableConfig:
    """Config for one chain/graph call: a readable run name, the service tag and the tracers."""
    return RunnableConfig(
        run_name=name,
        tags=[_service, *(tags or [])],
        metadata={"service": _service, **metadata},
        callbacks=list(_callbacks),
    )


def flush() -> None:
    """Send buffered Langfuse events (call before a short-lived script exits)."""
    if _callbacks:
        from langfuse import get_client

        get_client().flush()
