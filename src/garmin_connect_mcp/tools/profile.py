"""Profile, heart rate zone and women's health tools."""

from fastmcp import FastMCP

from ..output import compact, pick, render
from .common import READ_ONLY, DateArg, Deps


def register(mcp: FastMCP, deps: Deps) -> None:
    api = deps.api

    @mcp.tool(annotations=READ_ONLY)
    async def get_profile() -> str:
        """The Garmin account's settings (timezone, unit system, locale, training days)
        and heart rate zones."""
        settings = await api.user_settings()
        zones = await api.heart_rate_zones()
        data = {
            "settings": pick(
                settings if isinstance(settings, dict) else None,
                "timeZone",
                "measurementSystem",
                "preferredLocale",
                "firstDayOfWeek",
                "availableTrainingDays",
                "preferredLongTrainingDays",
                "wheelchairModeEnabled",
            ),
            "heart_rate_zones": compact(zones),
        }
        return render(compact(data))

    @mcp.tool(annotations=READ_ONLY)
    async def get_menstrual_cycle(date: DateArg = "today") -> str:
        """Menstrual cycle summary as of a date: day in cycle, current phase, predicted
        cycle length and ovulation, fertile window. Empty if cycle tracking is not used."""
        day = await deps.day(date)
        raw = await api.menstrual_cycle_summary(day)
        if not raw:
            return render({"date": day}, notes=["No menstrual cycle data for this date."])
        return render(compact(raw))
