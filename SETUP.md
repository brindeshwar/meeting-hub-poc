# Setup

> The full step-by-step account guide (all free tiers) lands with the move to the free LangChain
> stack; see `docs/STATUS.md` → Backlog #1. Until then:

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/).
2. From the repo root: `uv sync`, then `cp .env.example .env`.
3. Fill in `.env`. Every variable is described there; blank values mean "use the default".
4. Start the services in this order: `uv run jira-task-service`, `uv run meeting-hub`, then
   `uv run slack-bot` and/or `uv run streamlit run services/hub/streamlit_app.py`.
