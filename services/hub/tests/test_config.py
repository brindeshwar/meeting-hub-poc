from meeting_hub.config import Settings


def test_blank_values_in_env_file_mean_unset(tmp_path, monkeypatch):
    # The shared .env ships with blank placeholders; a blank token must not switch auth on.
    monkeypatch.delenv("MCP_AUTH_TOKEN", raising=False)
    env = tmp_path / ".env"
    env.write_text("DATABASE_URL=\nMCP_AUTH_TOKEN=\nMCP_PORT=\n")
    settings = Settings(_env_file=env)
    assert settings.mcp_auth_token is None
    assert settings.mcp_port == 8001


def test_blank_database_url_means_in_memory(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    env = tmp_path / ".env"
    env.write_text("DATABASE_URL=\n")
    assert Settings(_env_file=env).database_url is None
