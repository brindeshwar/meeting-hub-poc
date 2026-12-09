from datetime import date

import pytest

from meeting_common.dates import (
    DEADLINE_RULES,
    apply_deadline_phrases,
    deadline_context,
    first_weekday_after,
    resolve_deadline,
)

TUESDAY = date(2026, 12, 8)


def test_calendar_lists_the_next_two_weeks_with_names():
    ctx = deadline_context(TUESDAY)
    lines = ctx["calendar"].splitlines()
    assert lines[0] == "- Wednesday 2026-12-09"
    assert "- Tuesday 2026-12-15" in lines  # "next Tuesday" said on a Tuesday
    assert len(lines) == 14
    assert ctx["weekday"] == "Tuesday" and ctx["tomorrow"] == "2026-12-09"
    assert ctx["friday"] == "2026-12-11" and ctx["next_monday"] == "2026-12-14"


def test_rules_template_fills():
    text = DEADLINE_RULES.format(**deadline_context(TUESDAY))
    assert "{" not in text and "2026-12-15" in text


def test_first_weekday_after_is_strictly_after():
    assert first_weekday_after(TUESDAY, 1) == date(2026, 12, 15)  # Tuesday -> next week's
    assert first_weekday_after(TUESDAY, 2) == date(2026, 12, 9)
    assert first_weekday_after(date(2026, 12, 6), 2) == date(2026, 12, 9)  # Sunday -> Wednesday


SUNDAY = date(2026, 12, 6)


@pytest.mark.parametrize(
    ("phrase", "meeting", "expected"),
    [
        ("by Friday", SUNDAY, date(2026, 12, 11)),
        ("Next Wednesday is fine", SUNDAY, date(2026, 12, 9)),
        ("by end of day tomorrow", SUNDAY, date(2026, 12, 7)),
        ("by next Tuesday", TUESDAY, date(2026, 12, 15)),
        ("this Thursday", TUESDAY, date(2026, 12, 10)),
        ("Friday next week", TUESDAY, date(2026, 12, 18)),
        ("end of the week", TUESDAY, date(2026, 12, 11)),
        ("today", TUESDAY, TUESDAY),
        ("day after tomorrow", TUESDAY, date(2026, 12, 10)),
        ("Monday or Tuesday", TUESDAY, None),
        ("next week", TUESDAY, None),
        ("by December 20", TUESDAY, None),
        (None, TUESDAY, None),
    ],
)
def test_resolve_deadline(phrase, meeting, expected):
    assert resolve_deadline(phrase, meeting) == expected


def test_apply_deadline_phrases_overrides_only_resolvable_items():
    class Item:
        def __init__(self, phrase, due):
            self.due_phrase, self.due_date = phrase, due

    wrong, unknown = Item("by Friday", "2026-12-09"), Item("by December 20", "2026-12-20")
    apply_deadline_phrases([wrong, unknown], SUNDAY)
    assert wrong.due_date == "2026-12-11"
    assert unknown.due_date == "2026-12-20"
