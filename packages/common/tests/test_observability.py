import os

from meeting_common import observability
from meeting_common.llm import LLMSettings


def test_tracing_is_off_without_keys(monkeypatch):
    monkeypatch.delenv("LANGSMITH_TRACING", raising=False)
    enabled = observability.setup_tracing(LLMSettings(_env_file=None), "hub")
    assert enabled == []
    assert os.environ["LANGSMITH_TRACING"] == "false"
    config = observability.run_config("ingest", meeting_id="m1")
    assert config["callbacks"] == []
    assert config["tags"] == ["hub"] and config["metadata"]["meeting_id"] == "m1"


def test_langsmith_turns_on_from_settings(monkeypatch):
    for name in ("LANGSMITH_TRACING", "LANGSMITH_API_KEY", "LANGSMITH_PROJECT"):
        monkeypatch.delenv(name, raising=False)
    settings = LLMSettings(
        _env_file=None, langsmith_tracing=True, langsmith_api_key="k", langsmith_project="p"
    )
    assert observability.setup_tracing(settings, "slack") == ["langsmith"]
    assert os.environ["LANGSMITH_PROJECT"] == "p"
    monkeypatch.setenv("LANGSMITH_TRACING", "false")  # don't leak into other tests
