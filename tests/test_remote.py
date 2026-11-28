"""Remote mode: configuration, the GitHub allowlist, and what the HTTP server exposes."""

import httpx
import pytest
from starlette.testclient import TestClient

from garmin_connect_mcp.config import CLAUDE_REDIRECT_URIS, ConfigError, Settings
from garmin_connect_mcp.remote import AllowlistedGitHubTokenVerifier, build_github_auth
from garmin_connect_mcp.server import create_server

PUBLIC_URL = "https://garmin.example.ts.net"
REMOTE_ENV = {
    "GARMIN_MCP_PUBLIC_URL": PUBLIC_URL + "/",
    "GARMIN_MCP_GITHUB_CLIENT_ID": "client-id",
    "GARMIN_MCP_GITHUB_CLIENT_SECRET": "client-secret-that-is-long-enough",
    "GARMIN_MCP_ALLOWED_GITHUB_USERS": "Alice, bob",
}


def fake_github(logins_by_token: dict[str, str]) -> httpx.AsyncClient:
    """GitHub's REST API as far as token verification uses it."""

    def handle(request: httpx.Request) -> httpx.Response:
        token = request.headers.get("Authorization", "").removeprefix("Bearer ")
        if token not in logins_by_token:
            return httpx.Response(401)
        if request.url.path == "/user":
            return httpx.Response(200, json={"id": 1, "login": logins_by_token[token]})
        return httpx.Response(200, json=[])

    return httpx.AsyncClient(transport=httpx.MockTransport(handle))


def test_settings_are_read_from_the_environment():
    settings = Settings.from_env({**REMOTE_ENV, "GARMIN_MCP_PORT": "9000"})

    assert settings.public_url == PUBLIC_URL
    assert settings.port == 9000
    assert settings.host == "127.0.0.1"
    assert settings.allowed_github_users == ["Alice", "bob"]
    assert settings.allowed_redirect_uris == list(CLAUDE_REDIRECT_URIS)
    assert settings.insecure_no_auth is False


def test_remote_sign_in_refuses_to_start_half_configured():
    with pytest.raises(ConfigError) as excinfo:
        build_github_auth(Settings.from_env({"GARMIN_MCP_PUBLIC_URL": "http://insecure.example"}))

    message = str(excinfo.value)
    assert "GARMIN_MCP_GITHUB_CLIENT_ID is not set" in message
    assert "GARMIN_MCP_ALLOWED_GITHUB_USERS is not set" in message
    assert "must start with https://" in message


async def test_only_allowlisted_github_users_get_in():
    github = fake_github({"alice-token": "alice", "mallory-token": "mallory"})
    verifier = AllowlistedGitHubTokenVerifier(["Alice"], http_client=github, cache_ttl_seconds=None)

    accepted = await verifier.verify_token("alice-token")
    refused = await verifier.verify_token("mallory-token")
    invalid = await verifier.verify_token("garbage")

    assert accepted is not None and accepted.claims["login"] == "alice"
    assert refused is None
    assert invalid is None
    await github.aclose()


def test_an_empty_allowlist_is_rejected():
    with pytest.raises(ConfigError):
        AllowlistedGitHubTokenVerifier([" "])


@pytest.fixture
def remote_app(api, tmp_path, monkeypatch):
    monkeypatch.setenv("FASTMCP_HOME", str(tmp_path))  # keep OAuth state out of the real home
    server = create_server(
        api, timezone="UTC", auth=build_github_auth(Settings.from_env(REMOTE_ENV))
    )
    with TestClient(server.http_app(path="/mcp"), base_url=PUBLIC_URL) as client:
        yield client


def test_mcp_endpoint_demands_sign_in(remote_app):
    response = remote_app.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={"Accept": "application/json, text/event-stream"},
    )

    assert response.status_code == 401
    assert "resource_metadata" in response.headers["www-authenticate"]


def test_oauth_discovery_points_claude_at_this_server(remote_app):
    resource = remote_app.get("/.well-known/oauth-protected-resource/mcp").json()
    server_meta = remote_app.get("/.well-known/oauth-authorization-server").json()

    assert resource["resource"] == f"{PUBLIC_URL}/mcp"
    assert server_meta["issuer"].rstrip("/") == PUBLIC_URL
    assert server_meta["authorization_endpoint"] == f"{PUBLIC_URL}/authorize"
    assert server_meta["registration_endpoint"] == f"{PUBLIC_URL}/register"


def start_sign_in(client: TestClient, redirect_uri: str) -> httpx.Response:
    """Register an OAuth client the way Claude does, then begin the authorization flow."""
    registration = client.post(
        "/register",
        json={
            "client_name": "test",
            "redirect_uris": [redirect_uri],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
        },
    )
    assert registration.status_code == 201
    return client.get(
        "/authorize",
        params={
            "client_id": registration.json()["client_id"],
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "state": "xyz",
            "code_challenge": "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
            "code_challenge_method": "S256",
        },
        follow_redirects=False,
    )


def test_claude_can_start_sign_in(remote_app):
    response = start_sign_in(remote_app, "https://claude.ai/api/mcp/auth_callback")

    assert response.status_code in (200, 302)
    assert "evil" not in response.headers.get("location", "")


def test_other_clients_cannot_start_sign_in(remote_app):
    response = start_sign_in(remote_app, "https://evil.example/callback")

    assert response.status_code == 400
    assert "evil.example" not in response.headers.get("location", "")


def test_health_endpoint_needs_no_sign_in(remote_app):
    response = remote_app.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
