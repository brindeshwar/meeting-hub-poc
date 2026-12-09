import httpx
import pytest

from meeting_common.retry import is_transient, retry_async


def status_error(code: int, retry_after: str | None = None) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "https://example.test")
    headers = {"retry-after": retry_after} if retry_after else {}
    return httpx.HTTPStatusError(
        "x", request=request, response=httpx.Response(code, request=request, headers=headers)
    )


def test_what_counts_as_transient():
    assert is_transient(status_error(429)) and is_transient(status_error(503))
    assert not is_transient(status_error(400)) and not is_transient(status_error(401))
    assert is_transient(httpx.ConnectError("down"))
    assert not is_transient(ValueError("bug"))


async def test_retries_until_success():
    calls = []

    async def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise status_error(429, retry_after="0")
        return "ok"

    assert await retry_async(flaky, attempts=5, base_delay=0) == "ok"
    assert len(calls) == 3


async def test_gives_up_after_the_last_attempt():
    async def always_busy():
        raise status_error(429, retry_after="0")

    with pytest.raises(httpx.HTTPStatusError):
        await retry_async(always_busy, attempts=2, base_delay=0)


async def test_does_not_retry_permanent_errors():
    calls = []

    async def bad_request():
        calls.append(1)
        raise status_error(400)

    with pytest.raises(httpx.HTTPStatusError):
        await retry_async(bad_request, attempts=5, base_delay=0)
    assert calls == [1]
