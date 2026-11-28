"""Async client for the official Garmin Connect Personal API.

The Personal API is Garmin's supported way for individuals to read their own
Garmin Connect data. A user creates an API key at
https://connect.garmin.com/app/settings/personalApiToken; the key is exchanged
for a bearer token (a JWT valid for up to 24 hours), which authenticates
read-only GET requests against https://personal.connectapi.garmin.com.

Reference: https://developer.garmin.com/gc-developer-program/personal/
"""

from __future__ import annotations

import asyncio
import base64
import json
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import httpx

DEFAULT_BASE_URL = "https://personal.connectapi.garmin.com"
TOKEN_PATH = "/personalapitoken-service/personal-api/personal-api-key/token"
KEY_PAGE_URL = "https://connect.garmin.com/app/settings/personalApiToken"

# Same defaults as Garmin's own Python client, so a key saved by either tool works for both.
API_KEY_ENV_VAR = "GARMIN_PERSONAL_API_KEY"
API_KEY_FILE_ENV_VAR = "GARMIN_PERSONAL_API_KEY_FILE"
BASE_URL_ENV_VAR = "GARMIN_PERSONAL_API_BASE_URL"
DEFAULT_API_KEY_FILE = Path("~/.config/garmin/connect-personal-api-key")

# Renew the token this long before it expires so a request never races the expiry.
TOKEN_REFRESH_MARGIN_SECONDS = 15 * 60
# Used only when a token carries no readable expiry claim.
FALLBACK_TOKEN_LIFETIME_SECONDS = 60 * 60

JsonValue = dict[str, Any] | list[Any] | str | int | float | bool | None
QueryValue = str | int | float | bool | Sequence[str]


class GarminApiError(Exception):
    """A Garmin Personal API request failed; the message is safe to show to the user."""


class GarminAuthError(GarminApiError):
    """The Personal API key is missing, invalid, expired or revoked."""


class GarminRateLimitError(GarminApiError):
    """Garmin is rate limiting requests."""


def resolve_api_key(
    env: Mapping[str, str],
    *,
    default_key_file: Path = DEFAULT_API_KEY_FILE,
) -> str:
    """Find the Personal API key: the environment variable first, then the key file."""
    value = env.get(API_KEY_ENV_VAR, "").strip()
    if value:
        return value

    key_file = Path(env.get(API_KEY_FILE_ENV_VAR) or default_key_file).expanduser()
    try:
        value = key_file.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        value = ""
    if value:
        return value

    raise GarminAuthError(
        "No Garmin Personal API key configured. Create one at "
        f"{KEY_PAGE_URL}, then run 'garmin-connect-mcp setup' or set {API_KEY_ENV_VAR}."
    )


def save_api_key(key: str, key_file: Path = DEFAULT_API_KEY_FILE) -> Path:
    """Write the key to a file only the current user can read."""
    path = key_file.expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(mode=0o600, exist_ok=True)
    path.chmod(0o600)
    path.write_text(key.strip() + "\n", encoding="utf-8")
    return path


def _token_expiry(token: str, now: float) -> float:
    """Read the ``exp`` claim of a JWT without verifying it (Garmin verifies it)."""
    try:
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return float(claims["exp"])
    except (IndexError, KeyError, TypeError, ValueError):
        return now + FALLBACK_TOKEN_LIFETIME_SECONDS


def _error_for_status(response: httpx.Response, action: str) -> GarminApiError:
    status = response.status_code
    if status == 401:
        return GarminAuthError(
            "Garmin rejected the Personal API key: it may have expired, been deleted, or been "
            f"mistyped. Create a new key at {KEY_PAGE_URL} and update the server configuration."
        )
    if status == 403:
        return GarminApiError(f"Garmin refused access while {action} (HTTP 403).")
    if status == 429:
        return GarminRateLimitError(
            "Garmin is rate limiting requests. Wait a few minutes before trying again."
        )
    if status >= 500:
        return GarminApiError(
            f"Garmin's servers returned an error while {action} (HTTP {status}). Try again later."
        )
    detail = response.text.strip()[:300]
    suffix = f": {detail}" if detail else ""
    return GarminApiError(f"Garmin returned HTTP {status} while {action}{suffix}")


class PersonalApiClient:
    """Read-only client for the Garmin Connect Personal API.

    The bearer token is kept in memory and renewed automatically before it
    expires, or straight away if Garmin rejects it.
    """

    def __init__(
        self,
        api_key: str | Callable[[], str],
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._api_key = api_key
        self._clock = clock
        self._http = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            timeout=timeout,
            transport=transport,
            headers={"User-Agent": "garmin-connect-mcp"},
        )
        self._token: str | None = None
        self._token_expires_at = 0.0
        self._token_lock = asyncio.Lock()

    async def aclose(self) -> None:
        await self._http.aclose()

    def _key(self) -> str:
        return self._api_key() if callable(self._api_key) else self._api_key

    async def _bearer_token(self, *, force_refresh: bool = False) -> str:
        async with self._token_lock:
            now = self._clock()
            if (
                not force_refresh
                and self._token is not None
                and self._token_expires_at - now > TOKEN_REFRESH_MARGIN_SECONDS
            ):
                return self._token

            try:
                response = await self._http.post(
                    TOKEN_PATH,
                    headers={"Authorization": f"ApiKey {self._key()}", "Accept": "*/*"},
                )
            except httpx.HTTPError as exc:
                raise GarminApiError(f"Could not reach Garmin to sign in: {exc}") from exc
            if response.status_code != 200:
                raise _error_for_status(response, "exchanging the Personal API key for a token")

            token = response.text.strip()
            if not token:
                raise GarminApiError("Garmin returned an empty access token.")
            self._token = token
            self._token_expires_at = _token_expiry(token, now)
            return token

    async def get(
        self,
        path: str,
        params: Mapping[str, QueryValue | None] | None = None,
    ) -> JsonValue:
        """GET a Personal API path and return decoded JSON, or None when there is no data."""
        query = {k: v for k, v in (params or {}).items() if v is not None}
        action = f"reading {path}"

        response = await self._send_get(path, query, await self._bearer_token(), action)
        if response.status_code == 401:
            # The token was revoked or expired early: get a fresh one and retry once.
            token = await self._bearer_token(force_refresh=True)
            response = await self._send_get(path, query, token, action)

        if response.status_code in (204, 404):
            return None
        if response.status_code != 200:
            raise _error_for_status(response, action)
        if not response.content:
            return None
        return response.json()

    async def _send_get(
        self, path: str, query: Mapping[str, Any], token: str, action: str
    ) -> httpx.Response:
        try:
            return await self._http.get(
                path,
                params=query,
                headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            )
        except httpx.HTTPError as exc:
            raise GarminApiError(f"Could not reach Garmin while {action}: {exc}") from exc

    # ------------------------------------------------------------------
    # Endpoint wrappers (paths and limits from Garmin's Personal API spec)
    # ------------------------------------------------------------------

    async def user_settings(self) -> JsonValue:
        return await self.get("/userprofile-service/userprofile/settings")

    async def heart_rate_zones(self) -> JsonValue:
        return await self.get("/biometric-service/heartRateZones/v2")

    async def daily_summary(self, day: str) -> JsonValue:
        return await self.get("/usersummary-service/usersummary/daily", {"calendarDate": day})

    async def daily_summaries(self, start: str, end: str) -> JsonValue:
        """Up to 1 year per request."""
        return await self.get(
            "/usersummary-service/v2/dailysummaries", {"startDate": start, "endDate": end}
        )

    async def daily_stress(self, start: str, end: str) -> JsonValue:
        """Up to 28 days per request."""
        return await self.get(f"/usersummary-service/stats/stress/daily/{start}/{end}")

    async def daily_steps(self, start: str, end: str) -> JsonValue:
        """Up to 28 days per request."""
        return await self.get(f"/usersummary-service/stats/steps/daily/{start}/{end}")

    async def body_battery_reports(
        self, start: str, end: str, chunks: int | None = None
    ) -> JsonValue:
        """Up to 31 days per request."""
        return await self.get(
            "/wellness-service/wellness/bodyBattery/reports/daily",
            {"startDate": start, "endDate": end, "chunks": chunks},
        )

    async def daily_heart_rate(self, day: str) -> JsonValue:
        return await self.get("/wellness-service/wellness/dailyHeartRate", {"date": day})

    async def daily_spo2(self, day: str) -> JsonValue:
        return await self.get(f"/wellness-service/wellness/daily/spo2acclimation/{day}")

    async def daily_sleep(self, day: str) -> JsonValue:
        return await self.get("/sleep-service/sleep/dailySleep", {"date": day})

    async def sleep_summaries(self, start: str, end: str) -> JsonValue:
        """Up to 31 days per request."""
        return await self.get(
            "/sleep-service/sleep/dailySleepSummariesByDate", {"startDate": start, "endDate": end}
        )

    async def hrv(self, day: str) -> JsonValue:
        return await self.get(f"/hrv-service/hrv/{day}")

    async def hrv_summaries(self, start: str, end: str) -> JsonValue:
        return await self.get(f"/hrv-service/hrv/daily/{start}/{end}")

    async def vo2_max(self, start: str, end: str) -> JsonValue:
        return await self.get(f"/metrics-service/metrics/maxmet/daily/{start}/{end}")

    async def fitness_age(self, day: str) -> JsonValue:
        return await self.get(f"/fitnessage-service/fitnessage/v2/{day}")

    async def weight_range(self, start: str, end: str) -> JsonValue:
        """Up to 364 days per request."""
        return await self.get(f"/weight-service/weight/range/{start}/{end}")

    async def search_activities(self, **params: QueryValue | None) -> JsonValue:
        return await self.get("/activitylist-service/activities/search/activities", params)

    async def activity(self, activity_id: int) -> JsonValue:
        return await self.get(f"/activity-service/activity/{activity_id}")

    async def menstrual_cycle_summary(self, day: str) -> JsonValue:
        return await self.get(f"/periodichealth-service/menstrualcycle/summary/{day}")
