import logging
import math
import re
from collections import Counter
from typing import Any, Literal, Protocol

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from meeting_common.db import LazyPool
from meeting_hub.models import Chunk, MeetingRecord

logger = logging.getLogger(__name__)

SearchMode = Literal["hybrid", "vector"]
RRF_K = 60  # the standard reciprocal-rank-fusion constant


class MeetingStore(Protocol):
    async def save_meeting(self, meeting: MeetingRecord, chunks: list[Chunk]) -> None: ...

    async def get_meeting(self, meeting_id: str) -> MeetingRecord | None: ...

    async def delete_meeting(self, meeting_id: str) -> bool:
        """Remove a meeting and its chunks; False if it didn't exist."""
        ...

    async def list_meetings(self, limit: int | None) -> list[MeetingRecord]:
        """Newest first; `None` means all (used by re-embedding)."""
        ...

    async def search(
        self,
        query: str,
        vector: list[float],
        limit: int,
        meeting_id: str | None = None,
        mode: SearchMode = "hybrid",
    ) -> list[tuple[Chunk, float]]: ...

    async def close(self) -> None: ...


def rank(
    query: str,
    vector: list[float],
    candidates: list[Chunk],
    limit: int,
    mode: SearchMode = "hybrid",
) -> list[tuple[Chunk, float]]:
    """In-memory twin of `PostgresStore.search`: cosine ranking, fused with a keyword ranking by
    reciprocal rank fusion in hybrid mode."""
    by_vector = sorted(candidates, key=lambda c: _cosine(vector, c.embedding), reverse=True)
    if mode == "vector":
        return [(c, _cosine(vector, c.embedding)) for c in by_vector[:limit]]

    by_keyword = _keyword_ranking(query, candidates)
    fused: dict[int, float] = {}
    for ranking in (by_vector, by_keyword):
        for position, chunk in enumerate(ranking, 1):
            fused[id(chunk)] = fused.get(id(chunk), 0.0) + 1 / (RRF_K + position)
    lookup = {id(c): c for c in candidates}
    best = sorted(fused.items(), key=lambda kv: kv[1], reverse=True)[:limit]
    return [(lookup[key], score) for key, score in best]


class InMemoryStore:
    """Process-local store for demos and tests; everything is lost on restart."""

    def __init__(self) -> None:
        self._meetings: dict[str, MeetingRecord] = {}
        self._chunks: dict[str, list[Chunk]] = {}

    async def save_meeting(self, meeting: MeetingRecord, chunks: list[Chunk]) -> None:
        self._meetings[meeting.meeting_id] = meeting
        self._chunks[meeting.meeting_id] = chunks

    async def get_meeting(self, meeting_id: str) -> MeetingRecord | None:
        return self._meetings.get(meeting_id)

    async def delete_meeting(self, meeting_id: str) -> bool:
        self._chunks.pop(meeting_id, None)
        return self._meetings.pop(meeting_id, None) is not None

    async def list_meetings(self, limit: int | None) -> list[MeetingRecord]:
        ordered = sorted(self._meetings.values(), key=lambda m: m.held_at, reverse=True)
        return ordered if limit is None else ordered[:limit]

    async def search(
        self,
        query: str,
        vector: list[float],
        limit: int,
        meeting_id: str | None = None,
        mode: SearchMode = "hybrid",
    ) -> list[tuple[Chunk, float]]:
        candidates = (
            self._chunks.get(meeting_id, [])
            if meeting_id
            else [c for chunks in self._chunks.values() for c in chunks]
        )
        return rank(query, vector, candidates, limit, mode)

    async def close(self) -> None:
        return None


def _schema(dimensions: int) -> list[str]:
    return [
        "CREATE EXTENSION IF NOT EXISTS vector",
        """CREATE TABLE IF NOT EXISTS meetings (
            meeting_id text PRIMARY KEY,
            held_at timestamptz NOT NULL,
            record jsonb NOT NULL
        )""",
        "CREATE INDEX IF NOT EXISTS meetings_held_at ON meetings (held_at DESC)",
        f"""CREATE TABLE IF NOT EXISTS chunks (
            meeting_id text NOT NULL REFERENCES meetings (meeting_id) ON DELETE CASCADE,
            chunk_index int NOT NULL,
            meeting_title text NOT NULL DEFAULT '',
            text text NOT NULL,
            speakers text[] NOT NULL DEFAULT '{{}}',
            embedding vector({dimensions}) NOT NULL,
            tsv tsvector GENERATED ALWAYS AS
                (to_tsvector('english', meeting_title || ' ' || text)) STORED,
            PRIMARY KEY (meeting_id, chunk_index)
        )""",
        "CREATE INDEX IF NOT EXISTS chunks_embedding ON chunks "
        "USING hnsw (embedding vector_cosine_ops)",
        "CREATE INDEX IF NOT EXISTS chunks_tsv ON chunks USING gin (tsv)",
    ]


# Hybrid search in one round trip: a vector ranking (HNSW, cosine) and a full-text ranking
# (any query word may match), fused by reciprocal rank in SQL.
_HYBRID_SQL = """
WITH q AS (
    SELECT %(vector)s::vector AS v,
           replace(plainto_tsquery('english', %(query)s)::text, '&', '|') AS terms
),
vec AS (
    SELECT meeting_id, chunk_index,
           row_number() OVER (ORDER BY embedding <=> q.v) AS r
    FROM chunks, q
    WHERE %(meeting_id)s::text IS NULL OR meeting_id = %(meeting_id)s
    ORDER BY embedding <=> q.v
    LIMIT %(pool)s
),
txt AS (
    SELECT meeting_id, chunk_index,
           row_number() OVER (ORDER BY ts_rank_cd(tsv, q.terms::tsquery) DESC) AS r
    FROM chunks, q
    WHERE q.terms <> '' AND tsv @@ q.terms::tsquery
      AND (%(meeting_id)s::text IS NULL OR meeting_id = %(meeting_id)s)
    ORDER BY ts_rank_cd(tsv, q.terms::tsquery) DESC
    LIMIT %(pool)s
)
SELECT c.meeting_id, c.meeting_title, c.chunk_index, c.text, c.speakers,
       COALESCE(1.0 / (%(k)s + vec.r), 0) + COALESCE(1.0 / (%(k)s + txt.r), 0) AS score
FROM vec FULL OUTER JOIN txt USING (meeting_id, chunk_index)
JOIN chunks c USING (meeting_id, chunk_index)
ORDER BY score DESC
LIMIT %(limit)s
"""

_VECTOR_SQL = """
SELECT meeting_id, meeting_title, chunk_index, text, speakers,
       1 - (embedding <=> %(vector)s::vector) AS score
FROM chunks
WHERE %(meeting_id)s::text IS NULL OR meeting_id = %(meeting_id)s
ORDER BY embedding <=> %(vector)s::vector
LIMIT %(limit)s
"""


def _vector_literal(vector: list[float]) -> str:
    return "[" + ",".join(repr(float(x)) for x in vector) + "]"


class PostgresStore:
    """Postgres + pgvector (e.g. Neon's free tier). The schema is created on first use.

    Returned chunks carry no embedding: callers only need the text and metadata."""

    def __init__(self, url: str, *, dimensions: int) -> None:
        async def setup(conn: AsyncConnection[Any]) -> None:
            for statement in _schema(dimensions):
                await conn.execute(statement)

        self._pool = LazyPool(url, setup=setup)

    async def save_meeting(self, meeting: MeetingRecord, chunks: list[Chunk]) -> None:
        async with self._pool.connection() as conn, conn.transaction():
            await conn.execute(
                """INSERT INTO meetings (meeting_id, held_at, record) VALUES (%s, %s, %s)
                   ON CONFLICT (meeting_id) DO UPDATE
                   SET held_at = EXCLUDED.held_at, record = EXCLUDED.record""",
                (meeting.meeting_id, meeting.held_at, Jsonb(meeting.model_dump(mode="json"))),
            )
            await conn.execute("DELETE FROM chunks WHERE meeting_id = %s", (meeting.meeting_id,))
            if chunks:
                async with conn.cursor() as cur:
                    await cur.executemany(
                        """INSERT INTO chunks
                           (meeting_id, chunk_index, meeting_title, text, speakers, embedding)
                           VALUES (%s, %s, %s, %s, %s, %s::vector)""",
                        [
                            (
                                c.meeting_id,
                                c.chunk_index,
                                c.meeting_title,
                                c.text,
                                c.speakers,
                                _vector_literal(c.embedding),
                            )
                            for c in chunks
                        ],
                    )

    async def get_meeting(self, meeting_id: str) -> MeetingRecord | None:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "SELECT record FROM meetings WHERE meeting_id = %s", (meeting_id,)
            )
            row = await cur.fetchone()
        return MeetingRecord.model_validate(row["record"]) if row else None

    async def delete_meeting(self, meeting_id: str) -> bool:
        async with self._pool.connection() as conn:
            # Chunks go with it (ON DELETE CASCADE).
            cur = await conn.execute("DELETE FROM meetings WHERE meeting_id = %s", (meeting_id,))
        return cur.rowcount > 0

    async def list_meetings(self, limit: int | None) -> list[MeetingRecord]:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "SELECT record FROM meetings ORDER BY held_at DESC LIMIT %s", (limit,)
            )
            rows = await cur.fetchall()
        return [MeetingRecord.model_validate(r["record"]) for r in rows]

    async def search(
        self,
        query: str,
        vector: list[float],
        limit: int,
        meeting_id: str | None = None,
        mode: SearchMode = "hybrid",
    ) -> list[tuple[Chunk, float]]:
        params = {
            "vector": _vector_literal(vector),
            "query": query,
            "meeting_id": meeting_id,
            "limit": limit,
            "pool": limit * 4,  # each ranking over-fetches so fusion has overlap to work with
            "k": RRF_K,
        }
        async with self._pool.connection() as conn:
            cur = await conn.execute(_HYBRID_SQL if mode == "hybrid" else _VECTOR_SQL, params)
            rows = await cur.fetchall()
        return [(Chunk.model_validate(row), float(row.pop("score"))) for row in rows]

    async def close(self) -> None:
        await self._pool.close()


_WORD = re.compile(r"[a-z0-9]+")
# Lucene's English stopword list.
_STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "but",
        "by",
        "for",
        "if",
        "in",
        "into",
        "is",
        "it",
        "no",
        "not",
        "of",
        "on",
        "or",
        "such",
        "that",
        "the",
        "their",
        "then",
        "there",
        "these",
        "they",
        "this",
        "to",
        "was",
        "will",
        "with",
    ]
)


def _tokens(text: str) -> list[str]:
    return [t for t in _WORD.findall(text.lower()) if len(t) > 1 and t not in _STOPWORDS]


def _keyword_ranking(query: str, chunks: list[Chunk]) -> list[Chunk]:
    """Chunks containing query terms, ranked by IDF-weighted term frequency (a small BM25 cousin)."""
    terms = set(_tokens(query))
    if not terms or not chunks:
        return []
    counts = [Counter(_tokens(c.text)) for c in chunks]
    df = {t: sum(1 for c in counts if t in c) for t in terms}
    n = len(chunks)
    scored = []
    for chunk, count in zip(chunks, counts, strict=True):
        score = sum((1 + math.log(count[t])) * math.log(1 + n / df[t]) for t in terms if count[t])
        if score > 0:
            scored.append((score, chunk))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [chunk for _, chunk in scored]


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0
