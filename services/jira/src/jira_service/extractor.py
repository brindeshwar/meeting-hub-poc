"""Transcript → action items, as a small LangGraph: extract → validate → (retry once) → finalize."""

from datetime import date
from typing import Protocol, TypedDict

from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable
from langgraph.graph import END, START, StateGraph

from jira_service.models import ActionItem, ExtractedActionItems
from meeting_common.dates import DEADLINE_RULES, apply_deadline_phrases, deadline_context
from meeting_common.observability import run_config

# One extraction plus at most one retry with the validation problems fed back to the model.
MAX_ATTEMPTS = 2


class ExtractionError(RuntimeError):
    pass


class ActionItemExtractor(Protocol):
    def extract(self, transcript: str, meeting_date: date) -> list[ActionItem]: ...


PROMPT = (
    """You extract action items from meeting transcripts.

"""
    + DEADLINE_RULES
    + """
Assignee: the person who committed to the task. When a speaker commits themselves ("Julia: I'll post
the job ads"), that speaker is the assignee; when someone is asked and agrees ("Eve, can you own it?"
/ "Eve: Sure"), it is the person asked. Use null only when nobody took the task on.
Only fill due_date when the transcript states one; otherwise use null.
Dates are YYYY-MM-DD. An action item is a concrete task someone committed to.
List EVERY commitment: each "I'll ..." or accepted request is its own action item, even when several
people commit in a row or a line also contains a decision. Do not merge or skip any.
Return an empty list if there are none."""
)


class ExtractionState(TypedDict, total=False):
    transcript: str
    meeting_date: date
    items: list[ActionItem]
    problems: list[str]
    attempts: int


prompt_dates = deadline_context  # kept for callers and tests


def find_problems(items: list[ActionItem], meeting_date: date) -> list[str]:
    """What a second attempt should fix. (Malformed dates are already nulled by ActionItem.)"""
    problems: list[str] = []
    seen: set[str] = set()
    for item in items:
        if item.due_date is not None and date.fromisoformat(item.due_date) < meeting_date:
            problems.append(
                f"'{item.summary}': due_date {item.due_date} is before the meeting "
                f"({meeting_date.isoformat()}); check the year or use null"
            )
        key = item.summary.casefold()
        if key in seen:
            problems.append(f"'{item.summary}' appears more than once; merge the duplicates")
        seen.add(key)
    return problems


def clean(items: list[ActionItem], meeting_date: date) -> list[ActionItem]:
    """Last resort after the retry: drop past dates and duplicates rather than fail the request."""
    result: list[ActionItem] = []
    seen: set[str] = set()
    for item in items:
        key = item.summary.casefold()
        if key in seen:
            continue
        seen.add(key)
        if item.due_date is not None and date.fromisoformat(item.due_date) < meeting_date:
            item = item.model_copy(update={"due_date": None})
        result.append(item)
    return result


class LangGraphExtractor:
    """Uses any runnable that returns ``ExtractedActionItems`` (Groq with NIM fallback in prod)."""

    def __init__(self, model: Runnable) -> None:
        prompt = ChatPromptTemplate.from_messages(
            [("system", PROMPT), ("human", "Transcript:\n{transcript}{feedback}")]
        )
        self._chain = prompt | model
        self._graph = self._build()

    def _build(self):
        graph = StateGraph(ExtractionState)
        graph.add_node("extract", self._extract)
        graph.add_node("validate", self._validate)
        graph.add_node("finalize", self._finalize)
        graph.add_edge(START, "extract")
        graph.add_edge("extract", "validate")
        graph.add_conditional_edges("validate", self._after_validate, ["extract", "finalize"])
        graph.add_edge("finalize", END)
        return graph.compile(name="extract_action_items")

    def extract(self, transcript: str, meeting_date: date) -> list[ActionItem]:
        try:
            state = self._graph.invoke(
                ExtractionState(transcript=transcript, meeting_date=meeting_date, attempts=0),
                config=run_config("extract_action_items"),
            )
        except Exception as exc:
            raise ExtractionError(f"Could not extract action items: {exc}") from exc
        return state["items"]

    def _extract(self, state: ExtractionState) -> ExtractionState:
        problems = state.get("problems") or []
        feedback = (
            "\n\nYour previous answer had these problems. Fix them:\n- " + "\n- ".join(problems)
            if problems
            else ""
        )
        result = self._chain.invoke(
            {
                "transcript": state["transcript"],
                "feedback": feedback,
                **prompt_dates(state["meeting_date"]),
            }
        )
        if not isinstance(result, ExtractedActionItems):
            raise ExtractionError("The model did not return action items")
        apply_deadline_phrases(result.action_items, state["meeting_date"])
        return {"items": result.action_items, "attempts": state.get("attempts", 0) + 1}

    def _validate(self, state: ExtractionState) -> ExtractionState:
        return {"problems": find_problems(state["items"], state["meeting_date"])}

    def _after_validate(self, state: ExtractionState) -> str:
        if state["problems"] and state["attempts"] < MAX_ATTEMPTS:
            return "extract"
        return "finalize"

    def _finalize(self, state: ExtractionState) -> ExtractionState:
        return {"items": clean(state["items"], state["meeting_date"])}
