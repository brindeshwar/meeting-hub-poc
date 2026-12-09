from functools import lru_cache
from typing import Annotated, Literal

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import NoDecode, SettingsConfigDict

from meeting_common.llm import LLMSettings
from meeting_common.settings import find_env_file


class Settings(LLMSettings):
    """All configuration comes from environment variables (or a local .env file)."""

    model_config = SettingsConfigDict(
        env_file=find_env_file(),
        env_ignore_empty=True,  # a blank value in .env means "use the default"
        extra="ignore",
        populate_by_name=True,
    )

    # Cloudflare Workers AI embeddings (free tier). bge-m3 is multilingual, 1024-dim and fixed:
    # changing model or dimensions means recreating the vector index and re-embedding.
    cloudflare_account_id: str | None = None
    cloudflare_api_token: SecretStr | None = None
    embed_model: str = "@cf/baai/bge-m3"
    embedding_dimensions: int = 1024
    # Excerpts sent to the answer model, in characters. Groq's free tier allows 8K tokens a minute.
    answer_context_chars: int = 12_000

    # "hybrid" fuses vector and full-text search (catches names, acronyms, ticket IDs);
    # "vector" is semantic only and needs no Atlas Search text index.
    search_mode: Literal["hybrid", "vector"] = "hybrid"

    # "memory" keeps everything in-process (handy for demos); "mongo" uses MongoDB Atlas.
    store_backend: Literal["mongo", "memory"] = "mongo"
    mongo_uri: SecretStr | None = None
    mongo_db: str = "meeting_hub"
    meetings_collection: str = "meeting_records"
    chunks_collection: str = "meeting_chunks"
    vector_index_name: str = "meeting_chunks_vector_index"
    text_index_name: str = "meeting_chunks_text_index"

    mcp_host: str = "127.0.0.1"
    mcp_port: int = 8001
    # Endpoint auth. Either is enough when set; with neither the endpoint is open (localhost only).
    mcp_auth_token: SecretStr | None = None  # our own clients send "Authorization: Bearer ..."
    slack_signing_secret: SecretStr | None = None  # Slackbot MCP client (Slack identity auth)
    # Public hostnames the hub is reached through, e.g. "abc123.ngrok-free.app" (comma-separated).
    mcp_allowed_hosts: Annotated[list[str], NoDecode] = []

    # The Jira task service (services/jira). Leave unset to disable the Jira tool.
    jira_service_url: str | None = "http://127.0.0.1:8000"
    jira_service_api_key: SecretStr | None = None

    @field_validator("mcp_allowed_hosts", mode="before")
    @classmethod
    def _split_hosts(cls, value: object) -> object:
        if isinstance(value, str):
            return [h.strip() for h in value.split(",") if h.strip()]
        return value

    @model_validator(mode="after")
    def _mongo_needs_uri(self) -> "Settings":
        if self.store_backend == "mongo" and self.mongo_uri is None:
            raise ValueError("MONGO_URI is required when STORE_BACKEND=mongo")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
