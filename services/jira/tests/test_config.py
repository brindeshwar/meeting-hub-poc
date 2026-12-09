from jira_service.config import Settings

BASE = "JIRA_URL=https://x.atlassian.net\nJIRA_EMAIL=a@b.c\nJIRA_API_TOKEN=t\nJIRA_PROJECT_KEY=MH\n"


def test_shared_env_names(tmp_path, monkeypatch):
    for name in ("JIRA_SERVICE_API_KEY", "SERVICE_API_KEY", "JIRA_SERVICE_PORT", "PORT"):
        monkeypatch.delenv(name, raising=False)
    env = tmp_path / ".env"
    # PORT belongs to nobody now; the service reads its own prefixed names.
    env.write_text(BASE + "JIRA_SERVICE_API_KEY=shared\nJIRA_SERVICE_PORT=9000\nPORT=1\n")
    settings = Settings(_env_file=env)
    assert settings.service_api_key.get_secret_value() == "shared"
    assert settings.port == 9000


def test_legacy_service_api_key_name_still_works(tmp_path, monkeypatch):
    monkeypatch.delenv("JIRA_SERVICE_API_KEY", raising=False)
    env = tmp_path / ".env"
    env.write_text(BASE + "SERVICE_API_KEY=old\n")
    assert Settings(_env_file=env).service_api_key.get_secret_value() == "old"
