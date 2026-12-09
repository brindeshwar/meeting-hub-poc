"""Retry with exponential backoff for plain HTTP calls (the LLM SDKs retry by themselves)."""

from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable

import httpx

logger = logging.getLogger(__name__)


def is_transient(exc: BaseException) -> bool:
    """Rate limits, server errors and network failures are worth retrying; 4xx are not."""
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        return status == 429 or status >= 500
    return isinstance(exc, httpx.TransportError)


def _delay(exc: BaseException, attempt: int, base: float, cap: float) -> float:
    if isinstance(exc, httpx.HTTPStatusError):
        retry_after = exc.response.headers.get("retry-after")
        if retry_after and retry_after.replace(".", "", 1).isdigit():
            return min(float(retry_after), cap)
    return min(cap, base * 2**attempt) * (0.5 + random.random() / 2)


async def retry_async[T](
    call: Callable[[], Awaitable[T]],
    *,
    attempts: int,
    base_delay: float = 1.0,
    max_delay: float = 30.0,
    is_retryable: Callable[[BaseException], bool] = is_transient,
) -> T:
    for attempt in range(attempts):
        try:
            return await call()
        except Exception as exc:
            if attempt == attempts - 1 or not is_retryable(exc):
                raise
            wait = _delay(exc, attempt, base_delay, max_delay)
            logger.warning("Transient error (%s); retry %d in %.1fs", exc, attempt + 1, wait)
            await asyncio.sleep(wait)
    raise AssertionError("unreachable")
