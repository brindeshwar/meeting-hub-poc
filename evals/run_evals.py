"""Score the hub's extraction and question answering against a small labelled dataset.

    uv run python evals/run_evals.py                  # all meetings and questions
    uv run python evals/run_evals.py --min-score 0.8  # exit 1 below this overall score (CI-style)

Uses the real models from the root `.env` (Groq, NIM fallback, Cloudflare embeddings) with an
in-memory store, so it never touches your database. Meetings are ingested with fixed dates, so
relative deadlines ("by Friday") have one right answer.

What is scored:
- extraction: for each expected action item, was it found (owner + a keyword in the summary), and is
  its due date exactly right?
- answers: does the answer contain each expected fact (any listed alternative counts), and is the
  right meeting the top source? Questions with `"meeting": null` must be declined.

Writes a JSON report to `evals/results/` (gitignored). When LangSmith or Langfuse keys are set, every
model call is traced there too, tagged `eval`.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from meeting_common.aio import run
from meeting_common.observability import setup_tracing
from meeting_common.settings import load_env_file

HERE = Path(__file__).resolve().parent
DASHES = str.maketrans({c: "-" for c in "‐‑‒–—―−"})


def normalise(text: str) -> str:
    """Lower-case; every kind of hyphen and space becomes one space, so "dark-mode" (even with a
    non-breaking hyphen) matches "dark mode". Applied to both sides, so dates still match."""
    text = text.translate(DASHES).replace("-", " ")
    return " ".join(text.replace(" ", " ").lower().split())


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


@dataclass
class ItemScore:
    meeting: str
    owner: str
    expected_due: str | None
    found: bool
    due_correct: bool
    got: dict[str, Any] | None = None


@dataclass
class AnswerScore:
    question: str
    expected_meeting: str | None
    facts_found: int
    facts_total: int
    top_source_correct: bool
    answer: str
    sources: list[str] = field(default_factory=list)

    @property
    def fact_recall(self) -> float:
        return self.facts_found / self.facts_total if self.facts_total else 1.0


def score_items(meeting_id: str, expected: list[dict], extracted: list[Any]) -> list[ItemScore]:
    scores = []
    for want in expected:
        match = next(
            (
                item
                for item in extracted
                if item.assignee
                and want["owner"].lower() in item.assignee.lower()
                and any(k.lower() in item.summary.lower() for k in want["keywords"])
            ),
            None,
        )
        scores.append(
            ItemScore(
                meeting=meeting_id,
                owner=want["owner"],
                expected_due=want["due_date"],
                found=match is not None,
                due_correct=match is not None and match.due_date == want["due_date"],
                got=match.model_dump() if match else None,
            )
        )
    return scores


def score_answer(
    case: dict, answer: str, source_titles: list[str], titles: dict[str, str]
) -> AnswerScore:
    text = normalise(answer)
    found = sum(any(normalise(alt) in text for alt in group) for group in case["facts"])
    expected = case["meeting"]
    top_ok = bool(source_titles) and source_titles[0] == titles[expected] if expected else True
    return AnswerScore(
        question=case["question"],
        expected_meeting=expected,
        facts_found=found,
        facts_total=len(case["facts"]),
        top_source_correct=top_ok,
        answer=answer,
        sources=source_titles,
    )


async def evaluate(meetings: list[dict], questions: list[dict]) -> dict[str, Any]:
    from meeting_hub.config import Settings
    from meeting_hub.llm import LangChainLLM
    from meeting_hub.service import MeetingService
    from meeting_hub.store import InMemoryStore

    settings = Settings()
    setup_tracing(settings, "evals")
    service = MeetingService(
        InMemoryStore(), LangChainLLM(settings), search_mode=settings.search_mode
    )

    titles = {m["id"]: m["title"] for m in meetings}
    item_scores: list[ItemScore] = []
    for m in meetings:
        started = time.perf_counter()
        record = await service.ingest(
            m["title"], m["transcript"], held_at=datetime.fromisoformat(m["held_at"])
        )
        item_scores += score_items(m["id"], m["expected_action_items"], record.action_items)
        print(f"  ingested {m['title']!r} ({time.perf_counter() - started:.1f}s)", flush=True)

    answer_scores: list[AnswerScore] = []
    for case in questions:
        result = await service.ask(case["question"])
        sources = [hit.meeting_title for hit in result.sources]
        answer_scores.append(score_answer(case, result.answer, sources, titles))
    return {"items": item_scores, "answers": answer_scores}


def summarise(items: list[ItemScore], answers: list[AnswerScore]) -> dict[str, float]:
    def mean(values: list[float]) -> float:
        return sum(values) / len(values) if values else 0.0

    summary = {
        "action_items_found": mean([float(s.found) for s in items]),
        "due_dates_correct": mean([float(s.due_correct) for s in items]),
        "answer_fact_recall": mean([s.fact_recall for s in answers]),
        "answer_top_source": mean([float(s.top_source_correct) for s in answers]),
    }
    summary["overall"] = mean(list(summary.values()))
    return summary


def print_report(
    items: list[ItemScore], answers: list[AnswerScore], summary: dict[str, float]
) -> None:
    print("\nAction items")
    for s in items:
        mark = "ok " if s.found and s.due_correct else ("due" if s.found else "MISS")
        got_due = s.got["due_date"] if s.got else "-"
        print(f"  [{mark:4}] {s.meeting:12} {s.owner:8} expected {s.expected_due}, got {got_due}")
    print("\nAnswers")
    for s in answers:
        mark = "ok " if s.fact_recall == 1 and s.top_source_correct else "MISS"
        print(f"  [{mark:4}] {s.facts_found}/{s.facts_total} facts  {s.question}")
        if mark == "MISS":
            print(f"           answer: {s.answer[:300]!r}")
            print(f"           sources: {s.sources[:3]}")
    print("\nSummary")
    for name, value in summary.items():
        print(f"  {name:20} {value:.0%}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--min-score", type=float, default=0.0, help="fail below this overall score"
    )
    args = parser.parse_args()
    sys.stdout.reconfigure(errors="replace")
    load_env_file()

    meetings = load_jsonl(HERE / "meetings.jsonl")
    questions = load_jsonl(HERE / "questions.jsonl")
    print(f"Evaluating {len(meetings)} meetings and {len(questions)} questions", flush=True)
    results = run(evaluate(meetings, questions))
    items, answers = results["items"], results["answers"]
    summary = summarise(items, answers)
    print_report(items, answers, summary)

    out = HERE / "results"
    out.mkdir(exist_ok=True)
    path = out / f"{datetime.now():%Y%m%d-%H%M%S}.json"
    report = {
        "summary": summary,
        "items": [asdict(s) for s in items],
        "answers": [asdict(s) | {"fact_recall": s.fact_recall} for s in answers],
    }
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nReport: {path}")
    if summary["overall"] < args.min_score:
        sys.exit(
            f"overall score {summary['overall']:.0%} is below --min-score {args.min_score:.0%}"
        )


if __name__ == "__main__":
    main()
