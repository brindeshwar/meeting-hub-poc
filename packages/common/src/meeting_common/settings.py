"""Settings helpers shared by every service."""

from pathlib import Path


def find_env_file(start: Path | None = None, name: str = ".env") -> Path | None:
    """Return the nearest ``.env`` in ``start`` (default: the working directory) or a parent.

    The repo keeps one ``.env`` at its root, so a service started from the root or from its own
    folder finds the same file. In a container there is usually none; the environment is used.
    """
    here = (start or Path.cwd()).resolve()
    for folder in (here, *here.parents):
        candidate = folder / name
        if candidate.is_file():
            return candidate
    return None


def load_env_file(start: Path | None = None) -> Path | None:
    """Load the root ``.env`` into ``os.environ`` for scripts that read plain env vars.

    Values already set in the environment win. Returns the file that was loaded, if any.
    """
    from dotenv import load_dotenv

    env_file = find_env_file(start)
    if env_file is not None:
        load_dotenv(env_file, override=False)
    return env_file
