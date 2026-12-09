"""Run every check CI runs: ruff format, ruff lint, then each project's tests.

    uv run python scripts/check.py           # everything
    uv run python scripts/check.py hub jira  # only some projects' tests

Tests run once per project because each service has its own ``tests`` package and fakes.
"""

import subprocess
import sys

PROJECTS = {
    "common": "packages/common",
    "hub": "services/hub",
    "slack": "services/slack",
    "jira": "services/jira",
    "e2e": "e2e",
}


def run(*cmd: str) -> None:
    print("$", " ".join(cmd), flush=True)
    if subprocess.call(cmd) != 0:
        sys.exit(1)


def main() -> None:
    chosen = sys.argv[1:] or list(PROJECTS)
    unknown = [name for name in chosen if name not in PROJECTS]
    if unknown:
        sys.exit(f"unknown project(s): {', '.join(unknown)}; choose from {', '.join(PROJECTS)}")
    run("ruff", "format", "--check", ".")
    run("ruff", "check", ".")
    for name in chosen:
        run("pytest", "-q", PROJECTS[name])
    print("all checks passed")


if __name__ == "__main__":
    main()
