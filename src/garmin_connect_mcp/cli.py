"""Command-line entry point for Garmin Connect MCP."""

from __future__ import annotations

import asyncio
import getpass
import logging
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from . import __version__
from .api import (
    KEY_PAGE_URL,
    GarminApiError,
    PersonalApiClient,
    resolve_api_key,
    save_api_key,
)
from .config import ConfigError, Settings

USAGE = f"""\
garmin-connect-mcp {__version__} - Garmin Connect health data for Claude (official Personal API)

Usage:
  garmin-connect-mcp          Run the MCP server over stdio (Claude Desktop, Claude Code)
  garmin-connect-mcp serve    Run the MCP server over HTTP for remote use (Claude mobile/web)
  garmin-connect-mcp setup    Save your Garmin Personal API key and test it
  garmin-connect-mcp check    Test the configured key and show your account's timezone

Configuration is read from environment variables and from a .env file in the
current directory. See the README for all settings.
"""


def _settings() -> Settings:
    load_dotenv(Path.cwd() / ".env", override=False)
    return Settings.from_env(os.environ)


def _client(settings: Settings) -> PersonalApiClient:
    return PersonalApiClient(lambda: resolve_api_key(os.environ), base_url=settings.base_url)


async def _check(settings: Settings) -> str:
    api = _client(settings)
    try:
        profile = await api.user_settings()
    finally:
        await api.aclose()
    timezone = profile.get("timeZone") if isinstance(profile, dict) else None
    return f"Connected to Garmin Connect. Account timezone: {timezone or 'unknown'}."


def run_stdio() -> None:
    from .server import create_server

    settings = _settings()
    # No banner: it also triggers a PyPI update check on every start.
    create_server(_client(settings), timezone=settings.timezone).run(show_banner=False)


def run_http() -> None:
    from .remote import build_github_auth
    from .server import create_server

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    settings = _settings()
    resolve_api_key(os.environ)  # Fail at startup, not on the first request.

    if settings.insecure_no_auth:
        auth = None
        logging.warning(
            "GARMIN_MCP_INSECURE_NO_AUTH is set: ANYONE who can reach this server can read your "
            "Garmin data. Use this only for local testing, never behind a public URL."
        )
    else:
        auth = build_github_auth(settings)

    mcp = create_server(_client(settings), timezone=settings.timezone, auth=auth)
    mcp.run(
        transport="http",
        host=settings.host,
        port=settings.port,
        path="/mcp",
        show_banner=False,
    )


def run_setup() -> None:
    settings = _settings()
    print(f"Create a Personal API key at {KEY_PAGE_URL}")
    print("(Garmin shows the key only once; paste it here. Input is hidden.)\n")
    key = getpass.getpass("Garmin Personal API key: ").strip()
    if not key:
        sys.exit("No key entered.")
    os.environ["GARMIN_PERSONAL_API_KEY"] = key
    print(asyncio.run(_check(settings)))
    path = save_api_key(key)
    print(f"Key saved to {path} (readable only by you).")


def run_check() -> None:
    print(asyncio.run(_check(_settings())))


def main() -> None:
    args = sys.argv[1:]
    commands = {"serve": run_http, "setup": run_setup, "check": run_check}
    try:
        if not args:
            run_stdio()
        elif args[0] in commands and len(args) == 1:
            commands[args[0]]()
        elif args[0] in {"-h", "--help", "help"}:
            print(USAGE)
        elif args[0] in {"-V", "--version", "version"}:
            print(__version__)
        else:
            print(USAGE, file=sys.stderr)
            sys.exit(2)
    except (GarminApiError, ConfigError) as exc:
        sys.exit(f"Error: {exc}")


if __name__ == "__main__":
    main()
