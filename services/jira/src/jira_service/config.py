from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from meeting_common.settings import find_env_file


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=find_env_file(),
        env_ignore_empty=True,  # a blank value in .env means "use the default"
        extra="ignore",
        populate_by_name=True,
    )

    jira_url: str = Field(description="e.g. https://your-team.atlassian.net")
    jira_email: str
    jira_api_token: SecretStr
    # Validated so it can be placed in JQL safely.
    jira_project_key: str = Field(pattern=r"^[A-Z][A-Z0-9_]{1,19}$")
    jira_issue_type: str = "Task"

    google_api_key: SecretStr | None = None
    gemini_model: str = "gemini-3.5-flash-lite"
    # A little reasoning helps resolve "by Friday" etc.; minimal | low | medium | high.
    gemini_thinking_level: Literal["minimal", "low", "medium", "high"] = "low"

    # When set, callers must send it in the X-API-Key header (the MCP hub does).
    # The hub sends the same value; the shared .env names it JIRA_SERVICE_API_KEY.
    service_api_key: SecretStr | None = Field(
        None, validation_alias=AliasChoices("JIRA_SERVICE_API_KEY", "SERVICE_API_KEY")
    )

    # Prefixed because the repo shares one .env across services.
    host: str = Field("127.0.0.1", validation_alias="JIRA_SERVICE_HOST")
    port: int = Field(8000, validation_alias="JIRA_SERVICE_PORT")


@lru_cache
def get_settings() -> Settings:
    return Settings()
