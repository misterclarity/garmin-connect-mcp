"""Sign-in for the remote (HTTP) server: GitHub OAuth limited to an allowlist of accounts.

Claude's custom connectors authenticate with OAuth. FastMCP's OAuth proxy lets
GitHub act as the identity provider; on its own it would admit *any* GitHub
user, so every request is also checked against GARMIN_MCP_ALLOWED_GITHUB_USERS.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable

import httpx
from fastmcp.server.auth import AccessToken
from fastmcp.server.auth.oauth_proxy import OAuthProxy
from fastmcp.server.auth.providers.github import GitHubTokenVerifier

from .config import ConfigError, Settings

logger = logging.getLogger(__name__)

GITHUB_AUTHORIZE_URL = "https://github.com/login/oauth/authorize"
GITHUB_TOKEN_URL = "https://github.com/login/oauth/access_token"


class AllowlistedGitHubTokenVerifier(GitHubTokenVerifier):
    """Accept a GitHub token only if it belongs to one of the allowed GitHub logins."""

    def __init__(
        self,
        allowed_logins: Iterable[str],
        *,
        http_client: httpx.AsyncClient | None = None,
        cache_ttl_seconds: int | None = 300,
    ) -> None:
        # No scopes needed: reading the public profile (to learn the login) needs none.
        super().__init__(
            required_scopes=None,
            cache_ttl_seconds=cache_ttl_seconds,
            http_client=http_client,
        )
        self.allowed_logins = frozenset(
            login.strip().lower() for login in allowed_logins if login.strip()
        )
        if not self.allowed_logins:
            raise ConfigError("At least one allowed GitHub user is required.")

    async def verify_token(self, token: str) -> AccessToken | None:
        result = await super().verify_token(token)
        if result is None:
            return None
        login = str(result.claims.get("login") or "").lower()
        if login not in self.allowed_logins:
            logger.warning("Refused GitHub user %r: not in GARMIN_MCP_ALLOWED_GITHUB_USERS", login)
            return None
        return result


def build_github_auth(
    settings: Settings, *, http_client: httpx.AsyncClient | None = None
) -> OAuthProxy:
    problems = settings.remote_auth_problems()
    if problems:
        raise ConfigError("Remote sign-in is not configured: " + "; ".join(problems) + ".")
    assert settings.public_url and settings.github_client_id and settings.github_client_secret

    return OAuthProxy(
        upstream_authorization_endpoint=GITHUB_AUTHORIZE_URL,
        upstream_token_endpoint=GITHUB_TOKEN_URL,
        upstream_client_id=settings.github_client_id,
        upstream_client_secret=settings.github_client_secret,
        token_verifier=AllowlistedGitHubTokenVerifier(
            settings.allowed_github_users, http_client=http_client
        ),
        base_url=settings.public_url,
        issuer_url=settings.public_url,
        allowed_client_redirect_uris=settings.allowed_redirect_uris,
        jwt_signing_key=settings.jwt_signing_key,
    )
