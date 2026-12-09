"""Postgres connection pool shared by the services (Neon, or any Postgres with pgvector).

The pool opens lazily, inside whatever event loop first uses it, and runs a one-time setup
(schema, migrations) on a dedicated connection before handing out any other. Services can then
build their stores at import or start-up time without an event loop.
"""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

Setup = Callable[[AsyncConnection[Any]], Awaitable[None]]


class LazyPool(AsyncConnectionPool[AsyncConnection[dict[str, Any]]]):
    """An ``AsyncConnectionPool`` that opens itself and runs ``setup`` on first use."""

    def __init__(self, url: str, *, setup: Setup | None = None, max_size: int = 5) -> None:
        super().__init__(
            url,
            min_size=1,
            max_size=max_size,
            open=False,
            # Neon suspends idle computes: verify connections before handing them out.
            check=AsyncConnectionPool.check_connection,
            kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        )
        self._setup = setup
        self._ready = False
        self._ready_lock: asyncio.Lock | None = None

    async def getconn(self, timeout: float | None = None) -> AsyncConnection[dict[str, Any]]:
        if not self._ready:
            await self._open_and_setup()
        return await super().getconn(timeout)

    async def _open_and_setup(self) -> None:
        if self._ready_lock is None:
            self._ready_lock = asyncio.Lock()
        async with self._ready_lock:
            if self._ready:
                return
            await self.open(wait=True, timeout=30)
            if self._setup is not None:
                conn = await super().getconn()
                try:
                    await self._setup(conn)
                finally:
                    await self.putconn(conn)
            self._ready = True
