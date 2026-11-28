"""Daily wellness tools: stress, Body Battery, heart rate, SpO2 and daily summaries."""

from collections import defaultdict
from typing import Annotated, Any

from fastmcp import FastMCP
from pydantic import Field

from ..output import compact, minutes, pick, render
from .common import (
    READ_ONLY,
    DateArg,
    DaysArg,
    Deps,
    EndArg,
    StartArg,
    average,
    extreme,
    fetch_chunked,
    rows_from_descriptors,
)

STRESS_SCALE = "Garmin stress levels run 0-100: 0-25 rest, 26-50 low, 51-75 medium, 76-100 high."


def shape_battery_event(event: dict[str, Any]) -> dict[str, Any]:
    duration_ms = event.get("durationInMilliseconds")
    return compact(
        {
            "type": event.get("eventType"),
            "start_gmt": event.get("eventStartTimeGmt"),
            "duration_min": None if duration_ms is None else round(duration_ms / 60000),
            "impact": event.get("bodyBatteryImpact"),
            "feedback": event.get("shortFeedback") or event.get("feedbackType"),
        }
    )


def shape_daily_summary(raw: dict[str, Any]) -> dict[str, Any]:
    """Group the flat UserDailySummary into readable sections."""
    stress_minutes = {
        name: minutes(raw.get(f"{name}StressDuration"))
        for name in ("rest", "low", "medium", "high", "activity", "uncategorized")
    }
    events = [shape_battery_event(e) for e in raw.get("bodyBatteryActivityEventList") or []]
    feedback = raw.get("endOfDayBodyBatteryDynamicFeedbackEvent") or raw.get(
        "bodyBatteryDynamicFeedbackEvent"
    )
    return compact(
        {
            "date": raw.get("calendarDate"),
            "last_sync_gmt": raw.get("lastSyncTimestampGMT"),
            "stress": {
                "average": raw.get("averageStressLevel"),
                "max": raw.get("maxStressLevel"),
                "qualifier": raw.get("stressQualifier"),
                "minutes": stress_minutes,
                "percent_of_day": {
                    "rest": raw.get("restStressPercentage"),
                    "low": raw.get("lowStressPercentage"),
                    "medium": raw.get("mediumStressPercentage"),
                    "high": raw.get("highStressPercentage"),
                },
            },
            "body_battery": {
                "highest": raw.get("bodyBatteryHighestValue"),
                "lowest": raw.get("bodyBatteryLowestValue"),
                "most_recent": raw.get("bodyBatteryMostRecentValue"),
                "at_wake": raw.get("bodyBatteryAtWakeTime"),
                "charged": raw.get("bodyBatteryChargedValue"),
                "drained": raw.get("bodyBatteryDrainedValue"),
                "charged_during_sleep": raw.get("bodyBatteryDuringSleep"),
                "feedback": pick(feedback, "feedbackShortType", "feedbackLongType"),
                "events": events,
            },
            "heart_rate": {
                "resting": raw.get("restingHeartRate"),
                "resting_7_day_avg": raw.get("lastSevenDaysAvgRestingHeartRate"),
                "min": raw.get("minHeartRate"),
                "max": raw.get("maxHeartRate"),
                "abnormal_alerts": raw.get("abnormalHeartRateAlertsCount"),
            },
            "steps": {
                "total": raw.get("totalSteps"),
                "goal": raw.get("dailyStepGoal"),
                "distance_m": raw.get("totalDistanceMeters"),
            },
            "intensity_minutes": {
                "moderate": raw.get("moderateIntensityMinutes"),
                "vigorous": raw.get("vigorousIntensityMinutes"),
                "weekly_goal": raw.get("intensityMinutesGoal"),
            },
            "calories": {
                "total": raw.get("totalKilocalories"),
                "active": raw.get("activeKilocalories"),
                "resting": raw.get("bmrKilocalories"),
                "consumed": raw.get("consumedKilocalories"),
            },
            "time_minutes": {
                "highly_active": minutes(raw.get("highlyActiveSeconds")),
                "active": minutes(raw.get("activeSeconds")),
                "sedentary": minutes(raw.get("sedentarySeconds")),
                "sleeping": minutes(raw.get("sleepingSeconds")),
            },
            "spo2": {
                "average": raw.get("averageSpo2"),
                "lowest": raw.get("lowestSpo2"),
                "latest": raw.get("latestSpo2"),
            },
            "respiration": {
                "avg_waking": raw.get("avgWakingRespirationValue"),
                "lowest": raw.get("lowestRespirationValue"),
                "highest": raw.get("highestRespirationValue"),
            },
            "floors": {
                "ascended": raw.get("floorsAscended"),
                "descended": raw.get("floorsDescended"),
            },
            "hydration_ml": {
                "consumed": raw.get("hydrationValueInML"),
                "goal": raw.get("hydrationGoalInML"),
            },
        }
    )


def _ms_to_min(value: Any) -> int | None:
    return None if value is None else round(value / 60000)


def shape_trend_day(raw: dict[str, Any]) -> dict[str, Any]:
    stress = raw.get("stress") or {}
    battery = raw.get("bodyBattery") or {}
    heart = raw.get("heartRate") or {}
    movement = raw.get("movement") or {}
    intensity = raw.get("intensityMinutes") or {}
    return compact(
        {
            "date": raw.get("calendarDate"),
            "stress_avg": stress.get("avgLevel"),
            "stress_max": stress.get("maxLevel"),
            "stress_qualifier": stress.get("qualifier"),
            "high_stress_min": _ms_to_min(stress.get("highStressDurationInMillis")),
            "medium_stress_min": _ms_to_min(stress.get("mediumStressDurationInMillis")),
            "rest_min": _ms_to_min(stress.get("restDurationInMillis")),
            "body_battery_max": battery.get("maxValue"),
            "body_battery_min": battery.get("minValue"),
            "body_battery_charged": battery.get("chargedValue"),
            "body_battery_drained": battery.get("drainedValue"),
            "resting_hr": heart.get("restingValue"),
            "steps": (movement.get("steps") or {}).get("value"),
            "moderate_intensity_min": intensity.get("moderate"),
            "vigorous_intensity_min": intensity.get("vigorous"),
            "respiration_avg": (raw.get("respiration") or {}).get("avgValue"),
            "spo2_avg": (raw.get("pulseOx") or {}).get("avgValue"),
        }
    )


def _hourly_heart_rate(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    buckets: dict[str, list[int]] = defaultdict(list)
    for row in rows:
        stamp = next((v for k, v in row.items() if "time" in k.lower()), None)
        bpm = next((v for k, v in row.items() if "time" not in k.lower()), None)
        if isinstance(stamp, str) and isinstance(bpm, int | float) and bpm > 0:
            buckets[stamp[:13]].append(int(bpm))
    return [
        {"hour": f"{hour}:00", "avg": round(sum(v) / len(v)), "min": min(v), "max": max(v)}
        for hour, v in sorted(buckets.items())
    ]


def register(mcp: FastMCP, deps: Deps) -> None:
    api = deps.api

    @mcp.tool(annotations=READ_ONLY)
    async def get_daily_health(date: DateArg = "today") -> str:
        """Full health snapshot for one day: stress (average, max, minutes in each stress
        level), Body Battery (high, low, charged, drained, events that drained or charged
        it), resting heart rate, steps, intensity minutes, calories, SpO2, respiration and
        hydration. Best starting point for questions about a specific day."""
        day = await deps.day(date)
        raw = await api.daily_summary(day)
        if not isinstance(raw, dict) or not raw.get("includesWellnessData", True):
            return render(
                {"date": day},
                notes=["No wellness data for this date yet. Has the watch synced recently?"],
            )
        return render(shape_daily_summary(raw), notes=[STRESS_SCALE])

    @mcp.tool(annotations=READ_ONLY)
    async def get_health_trends(
        start_date: StartArg = None,
        end_date: EndArg = None,
        days: DaysArg = None,
    ) -> str:
        """One compact row per day for spotting trends over weeks or months: average and max
        stress, minutes of high stress, Body Battery range, resting heart rate, steps,
        intensity minutes, respiration and SpO2. Defaults to the last 14 days; covers up
        to a year per call."""
        start, end = await deps.range(start_date, end_date, days, default_days=14)
        items = await fetch_chunked(start, end, 365, api.daily_summaries)
        rows = [shape_trend_day(item) for item in items if isinstance(item, dict)]
        rows = [r for r in rows if len(r) > 1]
        summary = compact(
            {
                "period": f"{start} to {end}",
                "days_with_data": len(rows),
                "avg_stress": average([r.get("stress_avg") for r in rows]),
                "avg_resting_hr": average([r.get("resting_hr") for r in rows]),
                "avg_body_battery_max": average([r.get("body_battery_max") for r in rows]),
                "avg_body_battery_min": average([r.get("body_battery_min") for r in rows]),
                "avg_steps": average([r.get("steps") for r in rows], 0),
            }
        )
        return render(rows, summary=summary, notes=[STRESS_SCALE])

    @mcp.tool(annotations=READ_ONLY)
    async def get_stress(
        start_date: StartArg = None,
        end_date: EndArg = None,
        days: DaysArg = None,
    ) -> str:
        """Daily stress for a date range: overall stress level and minutes spent in high,
        medium, low and rest states each day, with the most and least stressful days.
        Defaults to the last 7 days; up to a year per call. Garmin's Personal API provides
        daily stress figures, not minute-by-minute readings."""
        start, end = await deps.range(start_date, end_date, days, default_days=7)
        items = await fetch_chunked(start, end, 28, api.daily_stress)
        rows = []
        for item in items:
            if not isinstance(item, dict):
                continue
            row: dict[str, Any] = {"date": item.get("calendarDate")}
            for key, value in (item.get("values") or {}).items():
                if key == "overallStressLevel":
                    row["stress_level"] = value
                elif key.endswith("Duration"):
                    # e.g. highStressDuration (seconds) -> high_minutes
                    level = key.removesuffix("Duration").removesuffix("Stress").lower()
                    row[f"{level}_minutes"] = minutes(value)
                else:
                    row[key] = value
            rows.append(compact(row))
        rows = [r for r in rows if r.get("stress_level") is not None and r["stress_level"] >= 0]
        summary = compact(
            {
                "period": f"{start} to {end}",
                "days_with_data": len(rows),
                "average_stress_level": average([r["stress_level"] for r in rows]),
                "most_stressful_day": extreme(rows, "stress_level", highest=True),
                "least_stressful_day": extreme(rows, "stress_level", highest=False),
            }
        )
        return render(rows, summary=summary, notes=[STRESS_SCALE])

    @mcp.tool(annotations=READ_ONLY)
    async def get_body_battery(
        start_date: StartArg = None,
        end_date: EndArg = None,
        days: DaysArg = None,
        intervals_per_day: Annotated[
            int,
            Field(
                description="Split each day into this many intervals and report the lowest "
                "and highest Body Battery in each (24 = hourly). Default 6 (4-hour blocks).",
                ge=1,
                le=24,
            ),
        ] = 6,
    ) -> str:
        """Body Battery for up to 31 days (default: just end_date): how much was charged and
        drained each day, its lowest/highest level through the day, and the events (sleep,
        activities, stress) that charged or drained it, with Garmin's feedback."""
        start, end = await deps.range(start_date, end_date, days, default_days=1, max_days=31)
        tz = await deps.calendar.timezone()
        reports = await api.body_battery_reports(
            start.isoformat(), end.isoformat(), chunks=intervals_per_day
        )
        days_out = []
        for report in reports if isinstance(reports, list) else []:
            if not isinstance(report, dict):
                continue
            feedback = report.get("endOfDayBodyBatteryDynamicFeedbackEvent") or report.get(
                "bodyBatteryDynamicFeedbackEvent"
            )
            days_out.append(
                compact(
                    {
                        "date": report.get("date"),
                        "charged": report.get("charged"),
                        "drained": report.get("drained"),
                        "levels": rows_from_descriptors(
                            report.get("bodyBatteryValuesArray"),
                            report.get("bodyBatteryValueDescriptorDTOList"),
                            "bodyBatteryValueDescriptorIndex",
                            "bodyBatteryValueDescriptorKey",
                            tz,
                        ),
                        "feedback": pick(feedback, "feedbackShortType", "feedbackLongType"),
                        "events": [
                            shape_battery_event(e)
                            for e in report.get("bodyBatteryActivityEvent") or []
                        ],
                    }
                )
            )
        return render(days_out, notes=["Body Battery runs 0-100; higher means more energy."])

    @mcp.tool(annotations=READ_ONLY)
    async def get_heart_rate(
        date: DateArg = "today",
        hourly: Annotated[
            bool, Field(description="Include average/min/max heart rate for each hour.")
        ] = True,
    ) -> str:
        """Heart rate for one day: resting, 7-day average resting, min and max, plus an
        hour-by-hour profile."""
        day = await deps.day(date)
        raw = await api.daily_heart_rate(day)
        if not isinstance(raw, dict):
            return render({"date": day}, notes=["No heart rate data for this date."])
        data: dict[str, Any] = {
            "date": day,
            "resting": raw.get("restingHeartRate"),
            "resting_7_day_avg": raw.get("lastSevenDaysAvgRestingHeartRate"),
            "min": raw.get("minHeartRate"),
            "max": raw.get("maxHeartRate"),
        }
        if hourly:
            readings = rows_from_descriptors(
                raw.get("heartRateValues"),
                raw.get("heartRateValueDescriptors"),
                "index",
                "key",
                await deps.calendar.timezone(),
            )
            data["hourly"] = _hourly_heart_rate(readings)
        return render(compact(data))

    @mcp.tool(annotations=READ_ONLY)
    async def get_spo2(
        date: DateArg = "today",
        hourly: Annotated[bool, Field(description="Include hourly SpO2 averages.")] = False,
    ) -> str:
        """Blood oxygen (Pulse Ox / SpO2) for one day: daily and sleep averages, lowest
        reading, latest reading and the 7-day average."""
        day = await deps.day(date)
        raw = await api.daily_spo2(day)
        if not isinstance(raw, dict):
            return render({"date": day}, notes=["No SpO2 data for this date."])
        data = pick(
            raw,
            "calendarDate",
            "averageSpO2",
            "lowestSpO2",
            "latestSpO2",
            "latestSpO2TimestampLocal",
            "avgSleepSpO2",
            "lastSevenDaysAvgSpO2",
        )
        if hourly:
            data["hourly_averages"] = rows_from_descriptors(
                raw.get("spO2HourlyAverages"),
                raw.get("spO2HourlyAveragesDescriptorList"),
                "spo2ValueDescIndex",
                "spo2ValueDescKey",
                await deps.calendar.timezone(),
            )
        return render(compact(data))
