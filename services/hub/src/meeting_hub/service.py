import logging
import uuid
from datetime import UTC, datetime
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from meeting_common.observability import run_config
from meeting_hub.chunking import chunk_transcript
from meeting_hub.jira_client import JiraServiceClient
from meeting_hub.llm import LLM
from meeting_hub.models import (
    Answer,
    Chunk,
    JiraSyncResult,
    MeetingInsights,
    MeetingRecord,
    SearchHit,
)
from meeting_hub.store import MeetingStore, SearchMode

logger = logging.getLogger(__name__)

MAX_RESULTS = 20
MAX_TRANSCRIPT_CHARS = 200_000
NO_RESULTS_ANSWER = "I couldn't find anything about that in the stored meetings."


class MeetingNotFoundError(LookupError):
    pass


class IngestState(TypedDict, total=False):
    meeting_id: str
    title: str
    transcript: str
    held_at: datetime
    insights: MeetingInsights
    chunks: list[Chunk]
    meeting: MeetingRecord


class MeetingService:
    """Business logic behind the MCP tools. Has no MCP-specific code so it is easy to test."""

    def __init__(
        self,
        store: MeetingStore,
        llm: LLM,
        jira: JiraServiceClient | None = None,
        *,
        search_mode: SearchMode = "hybrid",
    ) -> None:
        self._store = store
        self._llm = llm
        self._jira = jira
        self._search_mode = search_mode
        self._ingest_graph = self._build_ingest_graph()

    def _build_ingest_graph(self):
        """extract ∥ embed → save. Extraction and embedding are independent model calls, so
        LangGraph runs them in the same step, concurrently; each shows up as a node in traces."""
        graph = StateGraph(IngestState)
        graph.add_node("extract", self._extract_node)
        graph.add_node("embed", self._embed_node)
        graph.add_node("save", self._save_node)
        graph.add_edge(START, "extract")
        graph.add_edge(START, "embed")
        graph.add_edge(["extract", "embed"], "save")
        graph.add_edge("save", END)
        return graph.compile(name="ingest_meeting")

    async def _extract_node(self, state: IngestState) -> IngestState:
        insights = await self._llm.extract_insights(state["transcript"], state["held_at"].date())
        return {"insights": insights}

    async def _embed_node(self, state: IngestState) -> IngestState:
        chunks = await self._embed_chunks(state["meeting_id"], state["title"], state["transcript"])
        return {"chunks": chunks}

    async def _save_node(self, state: IngestState) -> IngestState:
        insights = state["insights"]
        meeting = MeetingRecord(
            meeting_id=state["meeting_id"],
            title=state["title"],
            held_at=state["held_at"],
            transcript=state["transcript"],
            summary=insights.summary,
            action_items=insights.action_items,
            user_stories=insights.user_stories,
        )
        await self._store.save_meeting(meeting, state["chunks"])
        return {"meeting": meeting}

    async def ingest(
        self,
        title: str,
        transcript: str,
        held_at: datetime | None = None,
        meeting_id: str | None = None,
    ) -> MeetingRecord:
        title, transcript = title.strip(), transcript.strip()
        if not title:
            raise ValueError("Meeting title cannot be empty.")
        if not transcript:
            raise ValueError("Transcript cannot be empty.")
        if len(transcript) > MAX_TRANSCRIPT_CHARS:
            raise ValueError(f"Transcript is longer than {MAX_TRANSCRIPT_CHARS} characters.")

        held_at = held_at or datetime.now(UTC)
        if held_at.tzinfo is None:
            held_at = held_at.replace(tzinfo=UTC)
        meeting_id = meeting_id or uuid.uuid4().hex

        result = await self._ingest_graph.ainvoke(
            IngestState(meeting_id=meeting_id, title=title, transcript=transcript, held_at=held_at),
            config=run_config("ingest_meeting", meeting_id=meeting_id),
        )
        meeting, chunks = result["meeting"], result["chunks"]
        logger.info("Ingested meeting %s (%r) with %d chunks", meeting_id, title, len(chunks))
        return meeting

    async def reembed(self, meeting_id: str | None = None) -> int:
        """Rebuild chunks and embeddings from stored transcripts (e.g. after changing the
        embedding model) without re-running insight extraction. Returns meetings processed."""
        meetings = (
            [await self.get_meeting(meeting_id, include_transcript=True)]
            if meeting_id
            else await self._store.list_meetings(None)
        )
        for meeting in meetings:
            if not meeting.transcript:
                logger.warning("Skipping %s: no stored transcript", meeting.meeting_id)
                continue
            chunks = await self._embed_chunks(meeting.meeting_id, meeting.title, meeting.transcript)
            await self._store.save_meeting(meeting, chunks)
            logger.info("Re-embedded %s (%d chunks)", meeting.meeting_id, len(chunks))
        return len(meetings)

    async def _embed_chunks(self, meeting_id: str, title: str, transcript: str) -> list[Chunk]:
        text_chunks = chunk_transcript(transcript)
        vectors = await self._llm.embed_documents([(title, c.text) for c in text_chunks])
        return [
            Chunk(
                meeting_id=meeting_id,
                meeting_title=title,
                chunk_index=i,
                text=c.text,
                speakers=c.speakers,
                embedding=vector,
            )
            for i, (c, vector) in enumerate(zip(text_chunks, vectors, strict=True))
        ]

    async def list_meetings(self, limit: int = 10) -> list[MeetingRecord]:
        meetings = await self._store.list_meetings(_clamp(limit))
        return [m.model_copy(update={"transcript": None}) for m in meetings]

    async def get_meeting(self, meeting_id: str, include_transcript: bool = False) -> MeetingRecord:
        meeting = await self._store.get_meeting(meeting_id)
        if meeting is None:
            raise MeetingNotFoundError(f"No meeting with id '{meeting_id}'.")
        return meeting if include_transcript else meeting.model_copy(update={"transcript": None})

    async def latest_meeting(self) -> MeetingRecord:
        meetings = await self._store.list_meetings(1)
        if not meetings:
            raise MeetingNotFoundError("No meetings have been stored yet.")
        return meetings[0].model_copy(update={"transcript": None})

    async def search(
        self, query: str, limit: int = 5, meeting_id: str | None = None
    ) -> list[SearchHit]:
        query = query.strip()
        if not query:
            raise ValueError("Search query cannot be empty.")
        vector = await self._llm.embed_query(query)
        matches = await self._store.search(
            query, vector, _clamp(limit), meeting_id, mode=self._search_mode
        )
        hits = []
        for chunk, score in matches:
            hits.append(
                SearchHit(
                    meeting_id=chunk.meeting_id,
                    meeting_title=chunk.meeting_title or "Unknown meeting",
                    chunk_index=chunk.chunk_index,
                    text=chunk.text,
                    speakers=chunk.speakers,
                    score=round(score, 4),
                )
            )
        return hits

    async def ask(self, question: str, limit: int = 5, meeting_id: str | None = None) -> Answer:
        hits = await self.search(question, limit, meeting_id)
        if not hits:
            return Answer(answer=NO_RESULTS_ANSWER, sources=[])
        notes = await self._action_item_notes(hits)
        return Answer(answer=await self._llm.answer(question, hits, notes), sources=hits)

    async def _action_item_notes(self, hits: list[SearchHit]) -> str:
        """The matched meetings' action items, so answers quote resolved dates, not "by Friday"."""
        lines: list[str] = []
        for meeting_id in dict.fromkeys(hit.meeting_id for hit in hits):
            meeting = await self._store.get_meeting(meeting_id)
            if meeting is None or not meeting.action_items:
                continue
            lines.append(f"Action items - {meeting.title}:")
            for item in meeting.action_items:
                owner = item.assignee or "unassigned"
                due = item.due_date or "no due date"
                lines.append(f"- {item.summary} (owner: {owner}; due: {due})")
        return "\n".join(lines)

    async def delete_meeting(self, meeting_id: str, confirm_title: str) -> MeetingRecord:
        """Delete a meeting and its search chunks. ``confirm_title`` must match the meeting's title,
        so a caller (or an agent) can't delete the wrong meeting by passing a stale id. Jira tickets
        created from it are left alone."""
        meeting = await self.get_meeting(meeting_id)
        if " ".join(confirm_title.lower().split()) != " ".join(meeting.title.lower().split()):
            raise ValueError(
                f"confirm_title '{confirm_title}' does not match the meeting's title "
                f"'{meeting.title}'; nothing was deleted."
            )
        await self._store.delete_meeting(meeting_id)
        logger.info("Deleted meeting %s ('%s')", meeting_id, meeting.title)
        return meeting

    async def find_meeting(self, title: str) -> MeetingRecord:
        """The one meeting whose title matches ``title`` (exactly, else as a case-insensitive part).

        Lets agents name a meeting instead of looking up its id first: they reliably skipped that
        step and silently got the latest meeting instead."""
        wanted = " ".join(title.lower().split())
        if not wanted:
            raise ValueError("Give a meeting title to look for.")
        meetings = await self._store.list_meetings(None)
        exact = [m for m in meetings if m.title.lower() == wanted]
        matches = exact or [m for m in meetings if wanted in m.title.lower()]
        if not matches:
            raise MeetingNotFoundError(f"No meeting titled like '{title}'.")
        if len(matches) > 1:
            titles = ", ".join(f"'{m.title}'" for m in matches[:5])
            raise ValueError(f"'{title}' matches several meetings ({titles}); be more specific.")
        return matches[0].model_copy(update={"transcript": None})

    async def send_action_items_to_jira(
        self, meeting_id: str | None = None, dry_run: bool = False
    ) -> JiraSyncResult:
        if self._jira is None:
            raise RuntimeError("The Jira integration is not configured (set JIRA_SERVICE_URL).")
        meeting = await (self.get_meeting(meeting_id) if meeting_id else self.latest_meeting())
        if not meeting.action_items:
            return JiraSyncResult(
                message=f"'{meeting.title}' has no action items to send.", results=[]
            )
        result = await self._jira.sync_action_items(
            meeting.action_items,
            meeting_id=meeting.meeting_id,
            meeting_title=meeting.title,
            dry_run=dry_run,
        )
        # Name the meeting, so a caller that relied on the "latest meeting" default can see which
        # one it got (an agent once previewed the wrong meeting's tickets without noticing).
        result.message = f"'{meeting.title}': {result.message}"
        return result

    async def close(self) -> None:
        await self._store.close()
        if self._jira is not None:
            await self._jira.close()


def _clamp(limit: int) -> int:
    return max(1, min(limit, MAX_RESULTS))
