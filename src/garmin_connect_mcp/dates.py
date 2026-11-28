"""Date parsing and range handling in the user's own timezone.

The server may run in UTC on a cloud VM while the watch wearer lives elsewhere,
so "today" is resolved in the timezone of the Garmin account (or an explicit
GARMIN_TIMEZONE), never the server's.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from datetime import date, datetime, timedelta, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

logger = logging.getLogger(__name__)


class DateError(ValueError):
    """The user supplied an unusable date or range."""


def parse_day(value: str, today: date) -> date:
    text = value.strip().lower()
    if text == "today":
        return today
    if text == "yesterday":
        return today - timedelta(days=1)
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise DateError(
            f"Invalid date '{value}'. Use YYYY-MM-DD, 'today' or 'yesterday'."
        ) from None


def resolve_range(
    start_date: str | None,
    end_date: str | None,
    days: int | None,
    today: date,
    *,
    default_days: int = 7,
    max_days: int = 366,
) -> tuple[date, date]:
    """Turn optional start/end/days arguments into an inclusive (start, end) range."""
    end = parse_day(end_date, today) if end_date else today
    if start_date:
        start = parse_day(start_date, today)
    else:
        count = default_days if days is None else days
        if count < 1:
            raise DateError("days must be at least 1.")
        start = end - timedelta(days=count - 1)

    if start > end:
        raise DateError(f"Start date {start} is after end date {end}.")
    span = (end - start).days + 1
    if span > max_days:
        raise DateError(f"The range covers {span} days; the maximum is {max_days}.")
    return start, end


def chunk_range(start: date, end: date, size: int) -> list[tuple[date, date]]:
    """Split an inclusive range into consecutive inclusive chunks of at most ``size`` days."""
    chunks = []
    cursor = start
    while cursor <= end:
        chunk_end = min(cursor + timedelta(days=size - 1), end)
        chunks.append((cursor, chunk_end))
        cursor = chunk_end + timedelta(days=1)
    return chunks


class UserCalendar:
    """Knows what 'today' is for the Garmin account holder."""

    def __init__(
        self,
        load_settings: Callable[[], Awaitable[Any]],
        timezone: str | None = None,
    ) -> None:
        self._load_settings = load_settings
        self._configured = timezone
        self._tz: tzinfo | None = None
        self._resolved = False

    async def timezone(self) -> tzinfo | None:
        if self._resolved:
            return self._tz
        name = self._configured
        if not name:
            try:
                settings = await self._load_settings()
            except Exception as exc:  # noqa: BLE001 - use server time now, retry next call
                logger.warning("Could not read the Garmin account timezone: %s", exc)
                return None
            name = settings.get("timeZone") if isinstance(settings, dict) else None
        self._tz = _zone(name)
        self._resolved = True
        return self._tz

    async def today(self) -> date:
        return datetime.now(await self.timezone()).date()


def _zone(name: str | None) -> tzinfo | None:
    if not name:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        logger.warning("Unknown timezone %r; using the server's local time", name)
        return None
