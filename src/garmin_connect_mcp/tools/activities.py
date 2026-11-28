"""Activity (workout) tools."""

from typing import Annotated, Any

from fastmcp import FastMCP
from pydantic import Field

from ..dates import parse_day
from ..output import compact, render
from .common import READ_ONLY, Deps, EndArg, StartArg


def _type_key(value: Any) -> Any:
    return value.get("typeKey") if isinstance(value, dict) else value


def _km(meters: Any) -> float | None:
    return round(meters / 1000, 2) if isinstance(meters, int | float) and meters else None


def _min(seconds: Any) -> float | None:
    return round(seconds / 60, 1) if isinstance(seconds, int | float) else None


def shape_activity_row(raw: dict[str, Any]) -> dict[str, Any]:
    return compact(
        {
            "id": raw.get("activityId"),
            "name": raw.get("activityName"),
            "type": _type_key(raw.get("activityType")),
            "start_local": raw.get("startTimeLocal"),
            "duration_min": _min(raw.get("duration")),
            "distance_km": _km(raw.get("distance")),
            "avg_hr": raw.get("averageHR"),
            "max_hr": raw.get("maxHR"),
            "calories": raw.get("calories"),
            "elevation_gain_m": raw.get("elevationGain"),
            "avg_speed_mps": raw.get("averageSpeed"),
            "aerobic_training_effect": raw.get("aerobicTrainingEffect"),
            "anaerobic_training_effect": raw.get("anaerobicTrainingEffect"),
            "training_effect_label": raw.get("trainingEffectLabel"),
            "training_load": raw.get("activityTrainingLoad"),
            "avg_stress": raw.get("avgStress"),
            "body_battery_change": raw.get("differenceBodyBattery"),
            "moderate_intensity_min": raw.get("moderateIntensityMinutes"),
            "vigorous_intensity_min": raw.get("vigorousIntensityMinutes"),
            "steps": raw.get("steps"),
            "is_pr": raw.get("pr") or raw.get("isPR") or None,
        }
    )


def register(mcp: FastMCP, deps: Deps) -> None:
    api = deps.api

    @mcp.tool(annotations=READ_ONLY)
    async def list_activities(
        start_date: StartArg = None,
        end_date: EndArg = None,
        activity_type: Annotated[
            str | None,
            Field(description="Parent activity type key, e.g. running, cycling, walking."),
        ] = None,
        search: Annotated[
            str | None, Field(description="Text to find in activity names and descriptions.")
        ] = None,
        limit: Annotated[int, Field(description="Activities per page.", ge=1, le=100)] = 20,
        offset: Annotated[int, Field(description="Activities to skip (paging).", ge=0)] = 0,
    ) -> str:
        """Recorded activities/workouts, newest first: type, start time, duration, distance,
        heart rate, calories, training effect and load, plus average stress and Body Battery
        change during the activity. Without dates, returns the most recent activities."""
        today = await deps.today()
        params: dict[str, Any] = {
            "start": offset,
            "limit": limit,
            "startDate": parse_day(start_date, today).isoformat() if start_date else None,
            "endDate": parse_day(end_date, today).isoformat() if end_date else None,
            "activityType": activity_type,
            "search": search,
        }
        raw = await api.search_activities(**params)
        activities = raw if isinstance(raw, list) else []
        rows = [shape_activity_row(a) for a in activities if isinstance(a, dict)]
        summary: dict[str, Any] = {"returned": len(rows)}
        if len(rows) == limit:
            summary["next_offset"] = offset + limit
        return render(rows, summary=summary)

    @mcp.tool(annotations=READ_ONLY)
    async def get_activity(
        activity_id: Annotated[int, Field(description="Activity id from list_activities.")],
    ) -> str:
        """Full detail for one activity: all summary metrics (pace/speed, heart rate,
        cadence, power, training effect, elevation, temperature, ...) and lap/split
        summaries. Durations are in seconds, distances in meters, speeds in m/s."""
        raw = await api.activity(activity_id)
        if not isinstance(raw, dict):
            return render({"id": activity_id}, notes=["Activity not found."])
        detail = dict(raw)
        detail["activityType"] = _type_key(detail.pop("activityTypeDTO", None))
        detail["eventType"] = _type_key(detail.pop("eventTypeDTO", None))
        detail.pop("timeZoneUnitDTO", None)
        return render(compact(detail))
