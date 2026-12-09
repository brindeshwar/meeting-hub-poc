"""The extraction graph with a scripted fake model: retry with feedback, cleanup, errors."""

from datetime import date

import pytest
from langchain_core.runnables import RunnableLambda

from jira_service.extractor import ExtractionError, LangGraphExtractor, clean, find_problems
from jira_service.models import ActionItem, ExtractedActionItems

MEETING_DAY = date(2026, 12, 9)  # a Wednesday


class ScriptedModel:
    """Returns the scripted answers in order and records the prompts it was given."""

    def __init__(self, *answers: list[ActionItem]) -> None:
        self.answers = list(answers)
        self.prompts: list[str] = []

    def __call__(self, prompt_value) -> ExtractedActionItems:
        self.prompts.append(prompt_value.to_string())
        return ExtractedActionItems(action_items=self.answers.pop(0))


def extractor(model: ScriptedModel) -> LangGraphExtractor:
    return LangGraphExtractor(RunnableLambda(model))


def test_good_answer_needs_one_call():
    model = ScriptedModel([ActionItem(summary="Ship it", due_date="2026-12-11")])
    items = extractor(model).extract("Eve: I'll ship it Friday", MEETING_DAY)
    assert [i.summary for i in items] == ["Ship it"]
    assert len(model.prompts) == 1
    assert "2026-12-11" in model.prompts[0]  # Friday resolved against the meeting date


def test_problems_are_sent_back_once_and_fixed():
    model = ScriptedModel(
        [ActionItem(summary="Ship it", due_date="2025-12-11"), ActionItem(summary="ship it")],
        [ActionItem(summary="Ship it", due_date="2026-12-11")],
    )
    items = extractor(model).extract("t", MEETING_DAY)
    assert items == [ActionItem(summary="Ship it", due_date="2026-12-11")]
    assert len(model.prompts) == 2
    assert "before the meeting" in model.prompts[1] and "more than once" in model.prompts[1]


def test_after_the_retry_bad_values_are_cleaned_not_fatal():
    bad = [ActionItem(summary="Ship it", due_date="2025-12-11"), ActionItem(summary="SHIP IT")]
    model = ScriptedModel(bad, bad)
    items = extractor(model).extract("t", MEETING_DAY)
    assert items == [ActionItem(summary="Ship it", due_date=None)]
    assert len(model.prompts) == 2


def test_model_failure_becomes_extraction_error():
    def boom(_):
        raise RuntimeError("429 from every provider")

    with pytest.raises(ExtractionError, match="429 from every provider"):
        LangGraphExtractor(RunnableLambda(boom)).extract("t", MEETING_DAY)


def test_find_problems_and_clean_agree():
    items = [ActionItem(summary="A", due_date="2026-01-01"), ActionItem(summary="a")]
    assert len(find_problems(items, MEETING_DAY)) == 2
    assert find_problems(clean(items, MEETING_DAY), MEETING_DAY) == []
