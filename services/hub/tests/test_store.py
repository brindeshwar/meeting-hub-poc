"""Both stores against the same behaviour. Postgres runs only when TEST_DATABASE_URL points at a
throwaway database with pgvector (CI starts one; locally e.g. the pgvector/pgvector Docker image).
Never point it at a real database: the tests drop the tables."""

import os
from datetime import UTC, datetime

import pytest

from meeting_hub.models import ActionItem, Chunk, MeetingRecord
from meeting_hub.store import InMemoryStore, PostgresStore

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
DIMS = 3


def _meeting(meeting_id: str, day: int) -> MeetingRecord:
    return MeetingRecord(
        meeting_id=meeting_id,
        title=f"Meeting {meeting_id}",
        held_at=datetime(2026, 12, day, tzinfo=UTC),
        summary="summary",
        action_items=[ActionItem(summary="Do the thing", assignee="Ana")],
        user_stories=[],
        transcript="Ana: hello",
    )


def _chunk(meeting_id: str, index: int, text: str, embedding: list[float]) -> Chunk:
    return Chunk(
        meeting_id=meeting_id,
        meeting_title=f"Meeting {meeting_id}",
        chunk_index=index,
        text=text,
        speakers=["Ana"],
        embedding=embedding,
    )


async def _fresh_postgres() -> PostgresStore:
    import psycopg

    async with await psycopg.AsyncConnection.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        await conn.execute("DROP TABLE IF EXISTS chunks, meetings")
    return PostgresStore(TEST_DATABASE_URL, dimensions=DIMS)


@pytest.fixture(
    params=[
        "memory",
        pytest.param(
            "postgres",
            marks=pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL not set"),
        ),
    ]
)
async def store(request):
    s = InMemoryStore() if request.param == "memory" else await _fresh_postgres()
    yield s
    await s.close()


async def test_round_trip_and_newest_first(store):
    first = _meeting("a", 1)
    await store.save_meeting(first, [_chunk("a", 0, "budget talk", [1.0, 0.0, 0.0])])
    await store.save_meeting(_meeting("b", 5), [_chunk("b", 0, "launch date", [0.0, 1.0, 0.0])])

    assert [m.meeting_id for m in await store.list_meetings(None)] == ["b", "a"]
    assert [m.meeting_id for m in await store.list_meetings(1)] == ["b"]
    assert await store.get_meeting("a") == first
    assert await store.get_meeting("missing") is None


async def test_hybrid_search_combines_vector_and_keywords(store):
    await store.save_meeting(
        _meeting("a", 1),
        [
            _chunk("a", 0, "We picked Postgres for billing", [1.0, 0.0, 0.0]),
            _chunk("a", 1, "Lunch plans for Friday", [0.0, 1.0, 0.0]),
            _chunk("a", 2, "Ticket POC-12 is blocked", [0.0, 0.0, 1.0]),
        ],
    )
    hits = await store.search("postgres billing", [0.9, 0.1, 0.0], limit=1)
    assert [(h.chunk_index, h.text) for h, _ in hits] == [(0, "We picked Postgres for billing")]
    assert hits[0][0].speakers == ["Ana"]

    # The keyword ranking lifts an exact token that the vector alone ranks last.
    hybrid = await store.search("POC-12 blocked", [1.0, 0.1, 0.0], limit=2)
    assert 2 in [h.chunk_index for h, _ in hybrid]

    vector_only = await store.search("", [0.0, 1.0, 0.0], limit=1, mode="vector")
    assert vector_only[0][0].chunk_index == 1
    assert vector_only[0][1] == pytest.approx(1.0)


async def test_resaving_replaces_chunks_and_filters_by_meeting(store):
    await store.save_meeting(_meeting("a", 1), [_chunk("a", 0, "old words", [1.0, 0.0, 0.0])])
    await store.save_meeting(_meeting("a", 1), [_chunk("a", 0, "new words", [1.0, 0.0, 0.0])])
    await store.save_meeting(_meeting("b", 2), [_chunk("b", 0, "other words", [1.0, 0.0, 0.0])])

    hits = await store.search("words", [1.0, 0.0, 0.0], limit=5, meeting_id="a")
    assert [h.text for h, _ in hits] == ["new words"]


async def test_delete_removes_the_meeting_and_its_chunks(store):
    await store.save_meeting(_meeting("a", 1), [_chunk("a", 0, "budget talk", [1.0, 0.0, 0.0])])
    await store.save_meeting(_meeting("b", 2), [_chunk("b", 0, "budget plan", [1.0, 0.0, 0.0])])

    assert await store.delete_meeting("a") is True
    assert await store.delete_meeting("a") is False  # already gone
    assert await store.get_meeting("a") is None
    hits = await store.search("budget", [1.0, 0.0, 0.0], limit=5)
    assert [h.meeting_id for h, _ in hits] == ["b"]
