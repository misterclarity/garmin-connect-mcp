"""Behaviour of the Personal API client against a fake Garmin server."""

import stat
import time
from pathlib import Path

import httpx
import pytest

from garmin_connect_mcp.api import (
    KEY_PAGE_URL,
    GarminApiError,
    GarminAuthError,
    GarminRateLimitError,
    PersonalApiClient,
    resolve_api_key,
    save_api_key,
)
from tests.fake_garmin import VALID_KEY, FakeGarmin

SETTINGS_PATH = "/userprofile-service/userprofile/settings"


@pytest.fixture
def garmin_with_settings(garmin: FakeGarmin) -> FakeGarmin:
    garmin.route(SETTINGS_PATH, {"timeZone": "Europe/Berlin"})
    return garmin


async def test_exchanges_the_key_once_and_reuses_the_token(garmin_with_settings, api):
    for _ in range(3):
        assert await api.user_settings() == {"timeZone": "Europe/Berlin"}

    assert len(garmin_with_settings.token_requests) == 1
    token_request = garmin_with_settings.token_requests[0]
    assert token_request.method == "POST"
    assert token_request.headers["Authorization"] == f"ApiKey {VALID_KEY}"
    for request in garmin_with_settings.data_requests():
        assert request.headers["Authorization"].startswith("Bearer ")


async def test_renews_the_token_shortly_before_it_expires(garmin_with_settings):
    now = [time.time()]
    garmin_with_settings.token_lifetime = 3600
    api = PersonalApiClient(
        VALID_KEY, transport=garmin_with_settings.transport(), clock=lambda: now[0]
    )

    await api.user_settings()
    now[0] += 30 * 60  # 30 minutes left: still comfortably valid
    await api.user_settings()
    assert len(garmin_with_settings.token_requests) == 1

    now[0] += 20 * 60  # 10 minutes left: inside the renewal margin
    await api.user_settings()
    assert len(garmin_with_settings.token_requests) == 2
    await api.aclose()


async def test_gets_a_fresh_token_when_garmin_rejects_the_current_one(garmin_with_settings, api):
    await api.user_settings()
    garmin_with_settings.revoked_tokens.update(garmin_with_settings.issued_tokens)

    assert await api.user_settings() == {"timeZone": "Europe/Berlin"}
    assert len(garmin_with_settings.token_requests) == 2


async def test_a_rejected_key_explains_how_to_get_a_new_one(garmin):
    api = PersonalApiClient("expired-key", transport=garmin.transport())

    with pytest.raises(GarminAuthError) as excinfo:
        await api.user_settings()

    assert KEY_PAGE_URL in str(excinfo.value)
    await api.aclose()


async def test_rate_limiting_is_reported_as_such(garmin, api):
    garmin.route(SETTINGS_PATH, httpx.Response(429))

    with pytest.raises(GarminRateLimitError):
        await api.user_settings()


async def test_server_errors_are_reported_without_crashing(garmin, api):
    garmin.route(SETTINGS_PATH, httpx.Response(503, text="maintenance"))

    with pytest.raises(GarminApiError, match="HTTP 503"):
        await api.user_settings()


async def test_missing_data_reads_as_none(garmin, api):
    assert await api.daily_summary("2026-11-20") is None


async def test_query_parameters_without_values_are_not_sent(garmin, api):
    garmin.route("/activitylist-service/activities/search/activities", [])

    await api.search_activities(start=0, limit=5, activityType=None)

    request = garmin.data_requests("/activitylist-service")[0]
    assert dict(request.url.params) == {"start": "0", "limit": "5"}


def test_key_comes_from_the_environment_first(tmp_path: Path):
    key_file = tmp_path / "key"
    key_file.write_text("from-file\n")

    env = {"GARMIN_PERSONAL_API_KEY": " from-env ", "GARMIN_PERSONAL_API_KEY_FILE": str(key_file)}

    assert resolve_api_key(env) == "from-env"


def test_key_falls_back_to_the_key_file(tmp_path: Path):
    key_file = tmp_path / "key"
    key_file.write_text("from-file\n")

    assert resolve_api_key({"GARMIN_PERSONAL_API_KEY_FILE": str(key_file)}) == "from-file"


def test_missing_key_tells_the_user_what_to_do(tmp_path: Path):
    with pytest.raises(GarminAuthError, match="garmin-connect-mcp setup"):
        resolve_api_key({}, default_key_file=tmp_path / "absent")


def test_saved_key_is_readable_only_by_its_owner(tmp_path: Path):
    path = save_api_key("  secret-key \n", tmp_path / "garmin" / "key")

    assert path.read_text() == "secret-key\n"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert resolve_api_key({"GARMIN_PERSONAL_API_KEY_FILE": str(path)}) == "secret-key"
