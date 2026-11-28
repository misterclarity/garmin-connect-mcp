"""Runtime configuration, read from environment variables (and an optional .env file)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from .api import BASE_URL_ENV_VAR, DEFAULT_BASE_URL

# Claude's OAuth callback addresses for custom connectors (claude.ai web, desktop and mobile).
CLAUDE_REDIRECT_URIS = (
    "https://claude.ai/api/mcp/auth_callback",
    "https://claude.com/api/mcp/auth_callback",
)


class ConfigError(ValueError):
    """The configuration is incomplete or unsafe."""


def _csv(value: str | None) -> list[str]:
    return [item.strip() for item in (value or "").split(",") if item.strip()]


def _flag(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    base_url: str = DEFAULT_BASE_URL
    timezone: str | None = None

    # Remote (HTTP) mode
    host: str = "127.0.0.1"
    port: int = 8000
    public_url: str | None = None
    github_client_id: str | None = None
    github_client_secret: str | None = None
    allowed_github_users: list[str] = field(default_factory=list)
    allowed_redirect_uris: list[str] = field(default_factory=lambda: list(CLAUDE_REDIRECT_URIS))
    jwt_signing_key: str | None = None
    insecure_no_auth: bool = False

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Settings:
        port_text = env.get("GARMIN_MCP_PORT", "8000")
        try:
            port = int(port_text)
        except ValueError:
            raise ConfigError(f"GARMIN_MCP_PORT must be a number, not {port_text!r}.") from None
        return cls(
            base_url=env.get(BASE_URL_ENV_VAR) or DEFAULT_BASE_URL,
            timezone=env.get("GARMIN_TIMEZONE") or None,
            host=env.get("GARMIN_MCP_HOST") or "127.0.0.1",
            port=port,
            public_url=(env.get("GARMIN_MCP_PUBLIC_URL") or "").rstrip("/") or None,
            github_client_id=env.get("GARMIN_MCP_GITHUB_CLIENT_ID") or None,
            github_client_secret=env.get("GARMIN_MCP_GITHUB_CLIENT_SECRET") or None,
            allowed_github_users=_csv(env.get("GARMIN_MCP_ALLOWED_GITHUB_USERS")),
            allowed_redirect_uris=_csv(env.get("GARMIN_MCP_ALLOWED_REDIRECT_URIS"))
            or list(CLAUDE_REDIRECT_URIS),
            jwt_signing_key=env.get("GARMIN_MCP_JWT_SIGNING_KEY") or None,
            insecure_no_auth=_flag(env.get("GARMIN_MCP_INSECURE_NO_AUTH")),
        )

    def remote_auth_problems(self) -> list[str]:
        """What is missing before the HTTP server can safely require GitHub sign-in."""
        required = {
            "GARMIN_MCP_PUBLIC_URL": self.public_url,
            "GARMIN_MCP_GITHUB_CLIENT_ID": self.github_client_id,
            "GARMIN_MCP_GITHUB_CLIENT_SECRET": self.github_client_secret,
            "GARMIN_MCP_ALLOWED_GITHUB_USERS": self.allowed_github_users,
        }
        problems = [f"{name} is not set" for name, value in required.items() if not value]
        if self.public_url and not self.public_url.startswith("https://"):
            problems.append("GARMIN_MCP_PUBLIC_URL must start with https://")
        return problems
