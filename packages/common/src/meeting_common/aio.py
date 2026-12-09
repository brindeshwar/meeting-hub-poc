"""Event-loop choice shared by the services.

psycopg's async driver can't run on Windows' default ``ProactorEventLoop``, so everything that may
talk to Postgres runs on a ``SelectorEventLoop``. On Linux and macOS that is already the default.
"""

import asyncio
from collections.abc import Coroutine
from typing import Any

# For uvicorn.run(..., loop=UVICORN_LOOP): a "module:attr" loop factory.
UVICORN_LOOP = "asyncio:SelectorEventLoop"


def run[T](main: Coroutine[Any, Any, T]) -> T:
    """``asyncio.run`` on a selector event loop."""
    return asyncio.run(main, loop_factory=asyncio.SelectorEventLoop)
