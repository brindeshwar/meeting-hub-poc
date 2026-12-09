from meeting_hub.config import Settings


def test_blank_values_in_env_file_mean_unset(tmp_path, monkeypatch):
    # The shared .env ships with blank placeholders; a blank token must not switch auth on.
    monkeypatch.delenv("MCP_AUTH_TOKEN", raising=False)
    env = tmp_path / ".env"
    env.write_text("GOOGLE_API_KEY=k\nSTORE_BACKEND=memory\nMCP_AUTH_TOKEN=\nMCP_PORT=\n")
    settings = Settings(_env_file=env)
    assert settings.mcp_auth_token is None
    assert settings.mcp_port == 8001
