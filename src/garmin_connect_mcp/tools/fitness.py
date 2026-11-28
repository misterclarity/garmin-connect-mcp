"""Fitness tools: VO2 max, fitness age and body weight."""

from typing import Any

from fastmcp import FastMCP

from ..output import compact, render
from .common import READ_ONLY, DaysArg, Deps, EndArg, StartArg, fetch_chunked


def vo2_max_changes(items: list[Any]) -> dict[str, list[dict[str, Any]]]:
    """Keep only the days where each sport's VO2 max estimate changed."""
    series: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        for sport in ("generic", "cycling", "rowing"):
            entry = item.get(sport)
            if not isinstance(entry, dict):
                continue
            value = entry.get("vo2MaxPreciseValue") or entry.get("vo2MaxValue")
            if value is None:
                continue
            points = series.setdefault(sport, [])
            if not points or points[-1]["vo2_max"] != value:
                points.append({"date": entry.get("calendarDate"), "vo2_max": value})
    return {("running/general" if k == "generic" else k): v for k, v in series.items()}


def register(mcp: FastMCP, deps: Deps) -> None:
    api = deps.api

    @mcp.tool(annotations=READ_ONLY)
    async def get_fitness(
        start_date: StartArg = None,
        end_date: EndArg = None,
        days: DaysArg = None,
    ) -> str:
        """VO2 max estimates over time (default: last 90 days, up to a year; only the days
        the estimate changed) and the latest Fitness Age as of end_date."""
        start, end = await deps.range(start_date, end_date, days, default_days=90)
        items = await fetch_chunked(start, end, 28, api.vo2_max)
        fitness_age = await api.fitness_age(end.isoformat())
        if isinstance(fitness_age, list):
            fitness_age = fitness_age[-1] if fitness_age else None
        data = {
            "period": f"{start} to {end}",
            "vo2_max": vo2_max_changes(items),
            "fitness_age": compact(fitness_age),
        }
        return render(compact(data))

    @mcp.tool(annotations=READ_ONLY)
    async def get_weight(
        start_date: StartArg = None,
        end_date: EndArg = None,
        days: DaysArg = None,
    ) -> str:
        """Weight and body composition entries (default: last 90 days, up to 364 days) with
        averages for the period. Weight is in kilograms."""
        start, end = await deps.range(start_date, end_date, days, default_days=90, max_days=364)
        raw = await api.weight_range(start.isoformat(), end.isoformat())
        if not isinstance(raw, dict):
            return render([], notes=["No weight entries in this period."])
        days_out = []
        for day in raw.get("dailyWeightSummaries") or []:
            latest = day.get("latestWeight") or {}
            days_out.append(
                compact(
                    {
                        "date": day.get("summaryDate"),
                        "weight_kg": latest.get("weight"),
                        "bmi": latest.get("bmi"),
                        "body_fat_pct": latest.get("bodyFat"),
                        "body_water_pct": latest.get("bodyWater"),
                        "muscle_mass": latest.get("muscleMass"),
                        "bone_mass": latest.get("boneMass"),
                        "entries": day.get("numOfWeightEntries"),
                    }
                )
            )
        average = compact(raw.get("totalAverage"))
        if isinstance(average, dict):
            average.pop("from", None)
            average.pop("until", None)
        return render(days_out, summary=compact({"period_average": average}))
