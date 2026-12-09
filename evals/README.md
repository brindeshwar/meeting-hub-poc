# Evals

A small labelled dataset for the hub's two model-driven jobs, scored with the real models.

| File | What it holds |
|---|---|
| `meetings.jsonl` | 4 meetings with fixed dates, plus the action items each should produce (owner, summary keywords, exact due date) |
| `questions.jsonl` | 10 questions with the facts a correct answer contains (any listed alternative counts) and the meeting it should come from; `"meeting": null` means the answer must decline |
| `run_evals.py` | Ingests the meetings, asks the questions, prints the scores and writes `results/<timestamp>.json` |

```bash
uv run python evals/run_evals.py
uv run python evals/run_evals.py --min-score 0.9   # exit 1 below 90 % overall
```

It needs `GROQ_API_KEY` (or `NVIDIA_API_KEY`) and the Cloudflare keys from the root `.env`. It uses an
in-memory store, so it never reads or writes your database. One run is about 4 extractions,
14 embedding calls and 10 answers, well inside the free tiers.

**Scores**

| Score | Meaning |
|---|---|
| `action_items_found` | the expected owner has an item whose summary contains one of the keywords |
| `due_dates_correct` | that item's due date is exactly right ("by Friday" said on a Monday has one answer) |
| `answer_fact_recall` | share of expected facts found in the answers |
| `answer_top_source` | the right meeting is the top search source |

The deadlines deliberately cover the phrasings that used to go wrong: "by Friday", "Wednesday next
week", "tomorrow", "today", "by the end of the week", "on Tuesday", an absolute date, and no date.

**Tracing:** when LangSmith or Langfuse keys are set, every model call of a run is traced there under
the service name `evals`. Uploading runs as LangSmith/Langfuse *experiments* (datasets with scores) is
not wired up yet.

**Adding cases:** add a line to either file. Keep due dates unambiguous for a human reader. "Next
Wednesday" said on a Monday is ambiguous; "Wednesday next week" is not.

Last full run, 2026-12-10: 100 % on all four scores.
