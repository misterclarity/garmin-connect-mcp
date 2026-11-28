"""Shape Garmin responses into compact JSON for the model.

Garmin payloads carry many internal IDs, nulls and duplicated UTC/local
timestamps. Dropping them keeps tool results small, which matters on mobile
where every token of a tool result counts against the conversation.
"""

import json
from datetime import UTC, datetime
from typing import Any

NOISE_KEYS = frozenset(
    {
        "userProfilePk",
        "userProfilePK",
        "userProfileId",
        "userId",
        "uuid",
        "activityUUID",
        "userDailySummaryId",
        "displayName",
        "ownerId",
        "ownerDisplayName",
        "ownerFullName",
        "ownerProfileImageUrlSmall",
        "ownerProfileImageUrlMedium",
        "ownerProfileImageUrlLarge",
        "deviceId",
        "accessControlRuleDTO",
        "deviceDisplayUnitsDTO",
        "metadataDTO",
        "privacy",
        "requestorRelationship",
        "activityLikeDisplayNames",
        "activityLikeFullNames",
        "activityLikeProfileImageUrls",
        "activityLikeAuthors",
        "createTimeStamp",
        "createTimestampGMT",
        "updateTimestampGMT",
    }
)

_EMPTY: tuple[Any, ...] = (None, "", [], {})


def _is_utc_duplicate(key: str, siblings: dict[str, Any]) -> bool:
    """True for e.g. ``startTimeGMT`` when ``startTimeLocal`` is also present."""
    for suffix in ("GMT", "Gmt"):
        if key.endswith(suffix) and f"{key[: -len(suffix)]}Local" in siblings:
            return True
    return False


def compact(value: Any) -> Any:
    """Recursively drop noise keys, empty values and UTC timestamps that have a local twin."""
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for key, item in value.items():
            if key in NOISE_KEYS or _is_utc_duplicate(key, value):
                continue
            cleaned = compact(item)
            if cleaned not in _EMPTY:
                result[key] = cleaned
        return result
    if isinstance(value, list):
        return [c for c in (compact(item) for item in value) if c not in _EMPTY]
    return value


def pick(source: dict[str, Any] | None, *keys: str) -> dict[str, Any]:
    """Select the non-empty values of ``keys`` from ``source``."""
    if not source:
        return {}
    return {k: source[k] for k in keys if source.get(k) not in _EMPTY}


def minutes(seconds: float | None) -> int | None:
    return None if seconds is None else round(seconds / 60)


def render(
    data: Any,
    *,
    summary: dict[str, Any] | None = None,
    notes: list[str] | None = None,
) -> str:
    """Serialise a tool result as compact JSON."""
    response: dict[str, Any] = {}
    if summary:
        response["summary"] = summary
    response["data"] = data
    if notes:
        response["notes"] = notes
    response["fetched_at"] = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return json.dumps(response, separators=(",", ":"), ensure_ascii=False)
