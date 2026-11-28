"""An in-process stand-in for Garmin's Personal API, used at the HTTP boundary."""

from __future__ import annotations

import base64
import json
import time
from collections.abc import Callable
from typing import Any, cast

import httpx

TOKEN_PATH = "/personalapitoken-service/personal-api/personal-api-key/token"
VALID_KEY = "test-personal-api-key"


def make_jwt(expires_at: float) -> str:
    def b64(data: dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")

    return f"{b64({'alg': 'RS256'})}.{b64({'exp': int(expires_at)})}.signature"


Handler = Callable[[httpx.Request], httpx.Response]


class FakeGarmin:
    """Serves the token endpoint plus canned JSON per path; records every request."""

    def __init__(self, *, token_lifetime: float = 24 * 3600) -> None:
        self.routes: dict[str, Any] = {}
        self.requests: list[httpx.Request] = []
        self.token_lifetime = token_lifetime
        self.issued_tokens: list[str] = []
        self.revoked_tokens: set[str] = set()
        self.valid_key = VALID_KEY

    def route(self, path: str, response: Any) -> None:
        """Register JSON (or a handler, or an httpx.Response) for a path.

        A path ending in "/" matches every path under it.
        """
        self.routes[path] = response

    def _lookup(self, path: str) -> Any:
        if path in self.routes:
            return self.routes[path]
        prefixes = [p for p in self.routes if p.endswith("/") and path.startswith(p)]
        return self.routes[max(prefixes, key=len)] if prefixes else None

    def data_requests(self, path_prefix: str = "/") -> list[httpx.Request]:
        return [
            r
            for r in self.requests
            if r.url.path != TOKEN_PATH and r.url.path.startswith(path_prefix)
        ]

    @property
    def token_requests(self) -> list[httpx.Request]:
        return [r for r in self.requests if r.url.path == TOKEN_PATH]

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path == TOKEN_PATH:
            return self._token(request)

        auth = request.headers.get("Authorization", "")
        token = auth.removeprefix("Bearer ")
        if token not in self.issued_tokens or token in self.revoked_tokens:
            return httpx.Response(401, text="invalid token")

        response = self._lookup(request.url.path)
        if response is None:
            return httpx.Response(404)
        if isinstance(response, httpx.Response):
            return response
        if callable(response):
            return cast(Handler, response)(request)
        return httpx.Response(200, json=response)

    def _token(self, request: httpx.Request) -> httpx.Response:
        if request.method != "POST":
            return httpx.Response(405)
        if request.headers.get("Authorization") != f"ApiKey {self.valid_key}":
            return httpx.Response(401, text="Unauthorized")
        token = make_jwt(time.time() + self.token_lifetime)
        # Make every token unique even when issued in the same second.
        token = f"{token}{len(self.issued_tokens)}"
        self.issued_tokens.append(token)
        return httpx.Response(200, text=token)
