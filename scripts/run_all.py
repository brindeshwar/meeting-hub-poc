"""Run the whole system with one command.

    uv run python scripts/run_all.py            # Jira service -> hub -> Slack bot
    uv run python scripts/run_all.py --ui       # ... plus the Streamlit UI
    uv run python scripts/run_all.py --no-slack # skip a service (also --no-jira)

Starts each service only after the one it depends on is accepting connections, prefixes every
output line with the service name, and stops everything on Ctrl-C or when any service exits.
Services whose settings are missing from `.env` are skipped with a note: no `JIRA_URL` means no Jira
service, and no Slack tokens means no bot. Everything in Docker instead: `docker compose up --build`.

`uv run` syncs the environment once before this script starts. The services then run straight from
`.venv`, so nothing re-syncs while they hold their executables open (on Windows that fails).
"""

import argparse
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from meeting_common.settings import load_env_file

ROOT = Path(__file__).resolve().parent.parent
BIN = Path(sys.executable).parent  # .venv/Scripts on Windows, .venv/bin elsewhere
COLOURS = {"jira": "\033[36m", "hub": "\033[35m", "slack": "\033[32m", "ui": "\033[33m"}
RESET = "\033[0m"
READY_TIMEOUT = 60.0


def env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or "").strip() or default


def port_open(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def slack_configured() -> bool:
    if env("SLACK_MODE", "socket") == "http":
        return bool(env("SLACK_SIGNING_SECRET") and env("SLACK_CLIENT_SECRET"))
    return bool(env("SLACK_BOT_TOKEN") and env("SLACK_APP_TOKEN"))


class Runner:
    def __init__(self, child_env: dict[str, str]) -> None:
        self.child_env = child_env
        self.procs: dict[str, subprocess.Popen[str]] = {}
        self.lock = threading.Lock()

    def say(self, name: str, line: str) -> None:
        with self.lock:
            print(f"{COLOURS.get(name, '')}[{name:5}]{RESET} {line}", flush=True)

    def start(self, name: str, args: list[str]) -> None:
        exe = BIN / args[0]
        if not exe.exists() and not exe.with_suffix(".exe").exists():
            raise SystemExit(f"{args[0]} not found in {BIN}; run `uv sync` first.")
        proc = subprocess.Popen(
            [str(exe), *args[1:]],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env={**self.child_env, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"},
        )
        self.procs[name] = proc
        threading.Thread(target=self._pipe, args=(name, proc), daemon=True).start()

    def _pipe(self, name: str, proc: subprocess.Popen[str]) -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            self.say(name, line.rstrip())

    def wait_for_port(self, name: str, port: int) -> None:
        deadline = time.monotonic() + READY_TIMEOUT
        while not port_open(port):
            if self.procs[name].poll() is not None:
                raise SystemExit(
                    f"{name} exited during startup (code {self.procs[name].returncode})"
                )
            if time.monotonic() > deadline:
                raise SystemExit(f"{name} did not open port {port} within {READY_TIMEOUT:.0f}s")
            time.sleep(0.5)

    def watch(self) -> int:
        """Block until a service exits; return its exit code."""
        while True:
            for name, proc in self.procs.items():
                if proc.poll() is not None:
                    self.say(name, f"exited with code {proc.returncode}; stopping the others")
                    return proc.returncode or 1
            time.sleep(0.5)

    def stop(self) -> None:
        for proc in self.procs.values():
            if proc.poll() is None:
                proc.terminate()
        deadline = time.monotonic() + 10
        for proc in self.procs.values():
            try:
                proc.wait(timeout=max(0.1, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                proc.kill()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--no-jira", action="store_true", help="don't start the Jira service")
    parser.add_argument("--no-slack", action="store_true", help="don't start the Slack bot")
    parser.add_argument("--ui", action="store_true", help="also start the Streamlit UI")
    args = parser.parse_args()

    # The services read `.env` themselves. Don't hand them its values as real environment variables:
    # some libraries react to those (Bolt switches to OAuth mode when it sees SLACK_CLIENT_ID).
    child_env = dict(os.environ)
    load_env_file()
    jira_port = int(env("JIRA_SERVICE_PORT", "8000"))
    hub_port = int(env("MCP_PORT", "8001"))
    busy = [p for p in (jira_port, hub_port) if port_open(p)]
    if busy:
        raise SystemExit(f"Port(s) {busy} already in use: is the system already running?")

    runner = Runner(child_env)
    code = 0
    try:
        if args.no_jira:
            print("Skipping the Jira service (--no-jira).")
        elif not env("JIRA_URL"):
            print("Skipping the Jira service: JIRA_URL is not set in .env (Jira tools will fail).")
        else:
            runner.start("jira", ["jira-task-service"])
            runner.wait_for_port("jira", jira_port)

        runner.start("hub", ["meeting-hub"])
        runner.wait_for_port("hub", hub_port)

        if args.no_slack:
            print("Skipping the Slack bot (--no-slack).")
        elif not slack_configured():
            print("Skipping the Slack bot: Slack tokens are not set in .env (see SETUP.md).")
        else:
            runner.start("slack", ["slack-bot"])

        if args.ui:
            runner.start("ui", ["streamlit", "run", "services/hub/streamlit_app.py"])

        print(
            f"\nRunning: {', '.join(runner.procs)}. Hub: http://127.0.0.1:{hub_port}/mcp"
            + (" · UI: http://localhost:8501" if args.ui else "")
            + ". Press Ctrl-C to stop everything.\n",
            flush=True,
        )
        code = runner.watch()
    except KeyboardInterrupt:
        print("\nStopping...", flush=True)
    finally:
        runner.stop()
    print("All services stopped.")
    return code


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    os.system("")  # turns on ANSI colours in the Windows console
    sys.exit(main())
