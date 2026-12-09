"""Relative-deadline help for the extraction prompts.

Models are unreliable at date arithmetic ("next Tuesday" said on a Tuesday came back as a
Saturday), so the prompt carries a ready-made calendar and fixed rules: the model looks dates up
instead of computing them.
"""

import re
from collections.abc import Iterable
from datetime import date, timedelta
from typing import Any

DEADLINE_RULES = """The meeting took place on {meeting_date} ({weekday}). Resolve relative deadlines
against that date using this calendar of the days after the meeting:
{calendar}
Rules: "today" is {meeting_date}; "tomorrow" is {tomorrow}. A weekday name ("Friday", "by Friday",
"next Friday", "this Friday") means the FIRST day with that name in the calendar, which is always
after the meeting. "End of week" means {friday}. "Next week" means the week starting {next_monday}.
Copy dates from the calendar; never compute them."""


def deadline_context(meeting_date: date, days: int = 14) -> dict[str, str]:
    """Values for DEADLINE_RULES: the meeting day plus a calendar of the following ``days`` days."""
    upcoming = [meeting_date + timedelta(days=i) for i in range(1, days + 1)]
    friday = meeting_date + timedelta(days=(4 - meeting_date.weekday()) % 7)
    return {
        "meeting_date": meeting_date.isoformat(),
        "weekday": meeting_date.strftime("%A"),
        "tomorrow": upcoming[0].isoformat(),
        "friday": friday.isoformat(),
        "next_monday": (meeting_date + timedelta(days=7 - meeting_date.weekday())).isoformat(),
        "calendar": "\n".join(f"- {d.strftime('%A')} {d.isoformat()}" for d in upcoming),
    }


def first_weekday_after(meeting_date: date, weekday: int) -> date:
    """The first date strictly after ``meeting_date`` with ``weekday`` (Monday=0)."""
    return meeting_date + timedelta(days=(weekday - meeting_date.weekday() - 1) % 7 + 1)


_WEEKDAYS = {
    name: i
    for i, names in enumerate(
        [
            ("monday", "mon"),
            ("tuesday", "tue", "tues"),
            ("wednesday", "wed"),
            ("thursday", "thu", "thur", "thurs"),
            ("friday", "fri"),
            ("saturday", "sat"),
            ("sunday", "sun"),
        ]
    )
    for name in names
}


def resolve_deadline(phrase: str | None, meeting_date: date) -> date | None:
    """Turn a spoken deadline ("by Friday", "end of day tomorrow") into a date, or None when the
    phrase isn't one of the common relative forms (then the model's own date is kept)."""
    if not phrase:
        return None
    words = re.findall(r"[a-z]+", phrase.lower())
    text = " ".join(words)
    if "day after tomorrow" in text:
        return meeting_date + timedelta(days=2)
    if "tomorrow" in words:
        return meeting_date + timedelta(days=1)
    if "today" in words or text in {"eod", "end of day", "by end of day", "by eod"}:
        return meeting_date
    if re.search(r"\b(end of (the )?week|eow)\b", text):
        return meeting_date + timedelta(days=(4 - meeting_date.weekday()) % 7)
    named = [_WEEKDAYS[w] for w in words if w in _WEEKDAYS]
    if len(named) != 1:
        return None  # no weekday, or an ambiguous "Monday or Tuesday"
    if "next week" in text or "week after" in text:
        next_monday = meeting_date + timedelta(days=7 - meeting_date.weekday())
        return next_monday + timedelta(days=named[0])
    return first_weekday_after(meeting_date, named[0])


def apply_deadline_phrases(items: Iterable[Any], meeting_date: date) -> None:
    """Overwrite each item's ``due_date`` when its ``due_phrase`` resolves deterministically."""
    for item in items:
        resolved = resolve_deadline(getattr(item, "due_phrase", None), meeting_date)
        if resolved is not None:
            item.due_date = resolved.isoformat()
