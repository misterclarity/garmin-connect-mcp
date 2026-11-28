"""Helpers shared by the tool modules."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, datetime, tzinfo
from statistics import mean
from typing import Annotated, Any

from mcp.types import ToolAnnotations
from pydantic import Field

from ..api import JsonValue, PersonalApiClient
from ..dates import UserCalendar, chunk_range, parse_day, resolve_range

READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=False)

DateArg = Annotated[str, Field(description="Date as YYYY-MM-DD, 'today' or 'yesterday'.")]
StartArg = Annotated[
    str | None,
    Field(description="First day (YYYY-MM-DD, 'today' or 'yesterday'). Omit to use `days`."),
]
EndArg = Annotated[str | None, Field(description="Last day, inclusive. Defaults to today.")]
DaysArg = Annotated[
    int | None,
    Field(description="Number of days ending on end_date (see the tool description).", ge=1),
]


@dataclass
class Deps:
    api: PersonalApiClient
    calendar: UserCalendar

    async def today(self) -> date:
        return await self.calendar.today()

    async def day(self, value: str) -> str:
        """Resolve 'today', 'yesterday' or YYYY-MM-DD to an ISO date in the user's timezone."""
        return parse_day(value, await self.today()).isoformat()

    async def range(
        self,
        start_date: str | None,
        end_date: str | None,
        days: int | None,
        *,
        default_days: int,
        max_days: int = 366,
    ) -> tuple[date, date]:
        return resolve_range(
            start_date,
            end_date,
            days,
            await self.today(),
            default_days=default_days,
            max_days=max_days,
        )


async def fetch_chunked(
    start: date,
    end: date,
    max_days: int,
    fetch: Callable[[str, str], Awaitable[JsonValue]],
) -> list[Any]:
    """Call a range endpoint in chunks that respect Garmin's per-request day limit."""
    items: list[Any] = []
    for chunk_start, chunk_end in chunk_range(start, end, max_days):
        result = await fetch(chunk_start.isoformat(), chunk_end.isoformat())
        if isinstance(result, dict) and isinstance(result.get("data"), list):
            result = result["data"]
        if isinstance(result, list):
            items.extend(result)
        elif result:
            items.append(result)
    return items


def epoch_ms_to_local(value: Any, tz: tzinfo | None) -> Any:
    """Convert an epoch-milliseconds timestamp to local ISO time; leave other values alone."""
    if isinstance(value, int | float) and value > 10**11:
        return datetime.fromtimestamp(value / 1000, tz).strftime("%Y-%m-%dT%H:%M")
    return value


def rows_from_descriptors(
    rows: list[Any] | None,
    descriptors: list[dict[str, Any]] | None,
    index_key: str,
    name_key: str,
    tz: tzinfo | None,
) -> list[dict[str, Any]]:
    """Turn Garmin's column-descriptor + value-array layout into a list of dicts."""
    if not rows or not descriptors:
        return []
    columns = {d[index_key]: d[name_key] for d in descriptors if index_key in d and name_key in d}
    out = []
    for row in rows:
        if not isinstance(row, list):
            continue
        out.append(
            {
                columns.get(i, f"col{i}"): epoch_ms_to_local(v, tz)
                for i, v in enumerate(row)
                if v is not None
            }
        )
    return out


def average(values: list[Any], digits: int = 1) -> float | None:
    numbers = [v for v in values if isinstance(v, int | float)]
    return round(mean(numbers), digits) if numbers else None


def extreme(rows: list[dict[str, Any]], key: str, *, highest: bool) -> dict[str, Any] | None:
    candidates = [r for r in rows if isinstance(r.get(key), int | float)]
    if not candidates:
        return None
    chosen = (max if highest else min)(candidates, key=lambda r: r[key])
    return {"date": chosen.get("date"), key: chosen[key]}
