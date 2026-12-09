import logging

from fastapi import FastAPI, Request
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from slack_bolt.adapter.fastapi.async_handler import AsyncSlackRequestHandler
from slack_bolt.adapter.socket_mode.async_handler import AsyncSocketModeHandler
from slack_bolt.async_app import AsyncApp
from slack_bolt.oauth.async_oauth_settings import AsyncOAuthSettings
from slack_sdk.oauth.installation_store import FileInstallationStore
from slack_sdk.oauth.state_store import FileOAuthStateStore

from meeting_common.aio import UVICORN_LOOP, run
from meeting_common.llm import chat_models
from meeting_common.observability import setup_tracing
from slack_bot.agent import MeetingAgent
from slack_bot.config import Settings, get_settings
from slack_bot.handlers import register
from slack_bot.hub import HubClient

logger = logging.getLogger(__name__)

BOT_SCOPES = [
    "app_mentions:read",
    "chat:write",  # messages, streaming, agent sessions, status
    "commands",
    "assistant:write",  # added by Slack when the app is declared as an agent
    "im:history",  # optional: answering DMs
]


def build_checkpointer(settings: Settings) -> BaseCheckpointSaver:
    """Per-thread agent memory: Postgres when DATABASE_URL is set (survives restarts), else memory."""
    if settings.database_url is None:
        logger.info("Agent memory: in-process (set DATABASE_URL to keep it across restarts)")
        return InMemorySaver()
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

    from meeting_common.db import LazyPool

    async def create_tables(conn) -> None:
        await AsyncPostgresSaver(conn).setup()

    logger.info("Agent memory: Postgres")
    # The pool opens (and creates the checkpoint tables) inside the event loop on first use.
    return AsyncPostgresSaver(
        LazyPool(settings.database_url.get_secret_value(), setup=create_tables)
    )


def build_bolt_app(settings: Settings) -> AsyncApp:
    if settings.slack_mode == "socket":
        assert settings.slack_bot_token is not None  # enforced by Settings
        app = AsyncApp(
            token=settings.slack_bot_token.get_secret_value(),
            signing_secret=(
                settings.slack_signing_secret.get_secret_value()
                if settings.slack_signing_secret
                else None
            ),
            # Socket Mode traffic is authenticated by the app-level token, not request signatures.
            request_verification_enabled=False,
        )
    else:
        assert settings.slack_signing_secret and settings.slack_client_secret
        app = AsyncApp(
            signing_secret=settings.slack_signing_secret.get_secret_value(),
            oauth_settings=AsyncOAuthSettings(
                client_id=settings.slack_client_id,
                client_secret=settings.slack_client_secret.get_secret_value(),
                scopes=BOT_SCOPES,
                installation_store=FileInstallationStore(base_dir=settings.installation_dir),
                state_store=FileOAuthStateStore(
                    expiration_seconds=600, base_dir=f"{settings.installation_dir}/.states"
                ),
            ),
        )

    hub = HubClient(
        settings.mcp_server_url,
        token=settings.mcp_auth_token.get_secret_value() if settings.mcp_auth_token else None,
    )
    model, *fallbacks = chat_models(settings, settings.chat_model, temperature=0.2)
    agent = MeetingAgent(hub, model, fallbacks=fallbacks, checkpointer=build_checkpointer(settings))
    register(app, hub, agent)
    return app


def build_http_app(bolt_app: AsyncApp) -> FastAPI:
    """HTTP mode: Slack events + the built-in 'Add to Slack' OAuth flow."""
    handler = AsyncSlackRequestHandler(bolt_app)
    api = FastAPI(title="Meeting Hub Slack bot")

    @api.post("/slack/events")
    async def events(request: Request):
        return await handler.handle(request)

    @api.get("/slack/install")
    async def install(request: Request):
        return await handler.handle(request)

    @api.get("/slack/oauth_redirect")
    async def oauth_redirect(request: Request):
        return await handler.handle(request)

    @api.get("/health")
    async def health():
        return {"status": "ok"}

    return api


async def run_socket_mode(settings: Settings) -> None:
    """Socket Mode. The app is built inside the running loop: the Postgres checkpointer needs one."""
    assert settings.slack_app_token is not None
    handler = AsyncSocketModeHandler(
        build_bolt_app(settings), settings.slack_app_token.get_secret_value()
    )
    logger.info("Starting in Socket Mode (meeting hub at %s)", settings.mcp_server_url)
    await handler.start_async()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    settings = get_settings()
    setup_tracing(settings, "slack")

    if settings.slack_mode == "socket":
        run(run_socket_mode(settings))
    else:
        import uvicorn

        logger.info("Starting HTTP mode on %s:%d", settings.host, settings.port)
        # factory=True: uvicorn builds the app inside its running loop (see run_socket_mode).
        uvicorn.run(
            lambda: build_http_app(build_bolt_app(settings)),
            factory=True,
            host=settings.host,
            port=settings.port,
            loop=UVICORN_LOOP,
        )


if __name__ == "__main__":
    main()
