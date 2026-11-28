"""Assemble the Garmin Connect MCP server."""

from collections.abc import Callable
from textwrap import dedent
from typing import Any

from fastmcp import FastMCP
from fastmcp.exceptions import ResourceError, ToolError
from fastmcp.server.auth import AuthProvider
from fastmcp.server.middleware import Middleware, MiddlewareContext
from starlette.requests import Request
from starlette.responses import JSONResponse

from . import __version__
from .api import GarminApiError, PersonalApiClient
from .dates import DateError, UserCalendar
from .output import render
from .tools import activities, fitness, profile, sleep, wellness
from .tools.common import Deps
from .tools.wellness import STRESS_SCALE, shape_daily_summary

INSTRUCTIONS = """\
Reads the user's own health and fitness data from Garmin Connect through Garmin's official
Personal API (read-only). Data comes from their Garmin watch via the Garmin Connect app, so
it is only as current as the last sync. Dates are in the user's local timezone.

Good starting points: get_daily_health for one day, get_stress / get_health_trends for
stress over time, get_sleep and get_hrv for recovery, list_activities for workouts.
"""


class FriendlyErrors(Middleware):
    """Turn Garmin and date errors into clear tool/resource errors for the model."""

    async def on_call_tool(self, context: MiddlewareContext, call_next: Callable[..., Any]):
        try:
            return await call_next(context)
        except (GarminApiError, DateError) as exc:
            raise ToolError(str(exc)) from exc

    async def on_read_resource(self, context: MiddlewareContext, call_next: Callable[..., Any]):
        try:
            return await call_next(context)
        except (GarminApiError, DateError) as exc:
            raise ResourceError(str(exc)) from exc


def create_server(
    api: PersonalApiClient,
    *,
    timezone: str | None = None,
    auth: AuthProvider | None = None,
) -> FastMCP:
    mcp = FastMCP(
        "Garmin Connect",
        instructions=INSTRUCTIONS,
        version=__version__,
        auth=auth,
    )
    mcp.add_middleware(FriendlyErrors())

    deps = Deps(api=api, calendar=UserCalendar(api.user_settings, timezone))
    for module in (wellness, sleep, activities, fitness, profile):
        module.register(mcp, deps)

    @mcp.resource("garmin://health/today", mime_type="application/json")
    async def health_today() -> str:
        """Today's health snapshot: stress, Body Battery, heart rate, steps and more."""
        day = (await deps.today()).isoformat()
        raw = await api.daily_summary(day)
        if not isinstance(raw, dict):
            return render({"date": day}, notes=["No data synced for today yet."])
        return render(shape_daily_summary(raw), notes=[STRESS_SCALE])

    _register_prompts(mcp)

    @mcp.custom_route("/health", methods=["GET"])
    async def healthcheck(request: Request) -> JSONResponse:
        return JSONResponse({"status": "ok", "version": __version__})

    return mcp


def _register_prompts(mcp: FastMCP) -> None:
    @mcp.prompt()
    def stress_report(days: int = 14) -> str:
        """Analyse my stress over recent days and what drives it."""
        return dedent(
            f"""
            Analyse my stress over the last {days} days.

            1. Use get_stress for the daily stress levels and time spent in high stress.
            2. Use get_health_trends for the same period to relate stress to Body Battery,
               resting heart rate and activity.
            3. Use get_sleep_trends and get_hrv to see whether sleep and HRV follow stress.
            4. Point out the most and least stressful days, weekday patterns and any trend.
            5. Suggest a few practical, specific ways to lower my stress.
            """
        ).strip()

    @mcp.prompt()
    def recovery_check() -> str:
        """Am I recovered enough to train hard today?"""
        return dedent(
            """
            Assess whether I'm recovered enough for a hard workout today.

            Use get_daily_health (Body Battery at wake, stress, resting heart rate vs its
            7-day average), get_sleep for last night, and get_hrv for the last 7 nights.
            Weigh them together and give a clear recommendation with the reasons.
            """
        ).strip()

    @mcp.prompt()
    def sleep_quality_report(days: int = 14) -> str:
        """Analyse my sleep quality over recent nights."""
        return dedent(
            f"""
            Analyse my sleep over the last {days} nights.

            Use get_sleep_trends for duration, stages and scores, get_hrv for overnight HRV,
            and get_sleep for the detail of any unusually good or bad night. Cover
            consistency, deep/REM sleep, sleep stress and concrete ways to sleep better.
            """
        ).strip()

    @mcp.prompt()
    def health_summary(days: int = 7) -> str:
        """A broad overview of my health over recent days."""
        return dedent(
            f"""
            Give me an overview of my health over the last {days} days.

            Use get_health_trends (stress, Body Battery, resting heart rate, steps),
            get_sleep_trends, get_hrv and list_activities. Highlight what is going well,
            what needs attention, and a few actionable suggestions.
            """
        ).strip()

    @mcp.prompt()
    def training_review(days: int = 30) -> str:
        """Review my recent training."""
        return dedent(
            f"""
            Review my training over the last {days} days.

            Use list_activities for the period (and get_activity for key sessions), and
            get_fitness for VO2 max. Cover volume, intensity, training effect and load,
            how my stress and Body Battery responded, and what to change next.
            """
        ).strip()
