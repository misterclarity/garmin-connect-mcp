"""Sleep and heart rate variability (HRV) tools."""

from typing import Any

from fastmcp import FastMCP

from ..output import compact, minutes, pick, render
from .common import READ_ONLY, DateArg, DaysArg, Deps, EndArg, StartArg, average, fetch_chunked


def _scores(raw: dict[str, Any]) -> dict[str, Any]:
    scores = raw.get("sleepScores") or {}
    return {
        name: pick(item, "value", "qualifierKey")
        for name, item in scores.items()
        if isinstance(item, dict)
    }


def shape_sleep_night(raw: dict[str, Any]) -> dict[str, Any]:
    return compact(
        {
            "date": raw.get("calendarDate"),
            "start_local": raw.get("sleepStartTimestampLocal"),
            "end_local": raw.get("sleepEndTimestampLocal"),
            "sleep_minutes": minutes(raw.get("sleepTimeSeconds")),
            "stages_minutes": {
                "deep": minutes(raw.get("deepSleepSeconds")),
                "light": minutes(raw.get("lightSleepSeconds")),
                "rem": minutes(raw.get("remSleepSeconds")),
                "awake": minutes(raw.get("awakeSleepSeconds")),
                "unmeasurable": minutes(raw.get("unmeasurableSleepSeconds")) or None,
            },
            "nap_minutes": minutes(raw.get("napTimeSeconds")) or None,
            "awake_count": raw.get("awakeCount"),
            "scores": _scores(raw),
            "feedback": raw.get("sleepScoreFeedback"),
            "insight": raw.get("sleepScoreInsight"),
            "personalized_insight": raw.get("sleepScorePersonalizedInsight"),
            "avg_sleep_stress": raw.get("avgSleepStress"),
            "avg_heart_rate": raw.get("avgHeartRate"),
            "spo2": {
                "average": raw.get("averageSpO2Value"),
                "lowest": raw.get("lowestSpO2Value"),
                "highest": raw.get("highestSpO2Value"),
            },
            "respiration": {
                "average": raw.get("averageRespirationValue"),
                "lowest": raw.get("lowestRespirationValue"),
                "highest": raw.get("highestRespirationValue"),
            },
            "breathing_disruption": raw.get("breathingDisruptionSeverity"),
            "sleep_need": pick(
                raw.get("sleepNeed"),
                "baseline",
                "actual",
                "feedback",
                "sleepHistoryAdjustment",
                "hrvAdjustment",
                "napAdjustment",
            ),
        }
    )


def shape_sleep_trend(raw: dict[str, Any]) -> dict[str, Any]:
    overall = (raw.get("sleepScores") or {}).get("overall") or {}
    return compact(
        {
            "date": raw.get("calendarDate"),
            "sleep_minutes": minutes(raw.get("sleepTimeSeconds")),
            "deep_minutes": minutes(raw.get("deepSleepSeconds")),
            "light_minutes": minutes(raw.get("lightSleepSeconds")),
            "rem_minutes": minutes(raw.get("remSleepSeconds")),
            "awake_minutes": minutes(raw.get("awakeSleepSeconds")),
            "score": overall.get("value"),
            "quality": overall.get("qualifierKey"),
            "avg_sleep_stress": raw.get("avgSleepStress"),
            "avg_heart_rate": raw.get("avgHeartRate"),
            "avg_respiration": raw.get("averageRespirationValue"),
            "avg_spo2": raw.get("averageSpO2Value"),
        }
    )


def register(mcp: FastMCP, deps: Deps) -> None:
    api = deps.api

    @mcp.tool(annotations=READ_ONLY)
    async def get_sleep(date: DateArg = "today") -> str:
        """Detailed sleep for the night ending on `date` (so 'today' is last night): sleep
        and stage durations, sleep score with its components, Garmin's feedback, average
        stress during sleep, heart rate, SpO2, respiration and sleep need."""
        day = await deps.day(date)
        raw = await api.daily_sleep(day)
        night = raw.get("dailySleepDTO", raw) if isinstance(raw, dict) else None
        if not isinstance(night, dict) or not night.get("sleepTimeSeconds"):
            return render({"date": day}, notes=["No sleep recorded for this night."])
        return render(shape_sleep_night(night))

    @mcp.tool(annotations=READ_ONLY)
    async def get_sleep_trends(
        start_date: StartArg = None,
        end_date: EndArg = None,
        days: DaysArg = None,
    ) -> str:
        """One row per night (default: last 14 nights, up to a year): sleep duration,
        stages, sleep score, average sleep stress, heart rate, respiration and SpO2,
        with averages for the period."""
        start, end = await deps.range(start_date, end_date, days, default_days=14)
        items = await fetch_chunked(start, end, 31, api.sleep_summaries)
        rows = [shape_sleep_trend(item) for item in items if isinstance(item, dict)]
        rows = [r for r in rows if r.get("sleep_minutes")]
        summary = compact(
            {
                "period": f"{start} to {end}",
                "nights_with_data": len(rows),
                "avg_sleep_minutes": average([r.get("sleep_minutes") for r in rows], 0),
                "avg_deep_minutes": average([r.get("deep_minutes") for r in rows], 0),
                "avg_rem_minutes": average([r.get("rem_minutes") for r in rows], 0),
                "avg_score": average([r.get("score") for r in rows]),
                "avg_sleep_stress": average([r.get("avg_sleep_stress") for r in rows]),
            }
        )
        return render(rows, summary=summary)

    @mcp.tool(annotations=READ_ONLY)
    async def get_hrv(
        start_date: StartArg = None,
        end_date: EndArg = None,
        days: DaysArg = None,
    ) -> str:
        """Overnight heart rate variability (HRV) per night (default: last 7 nights, up to a
        year): last-night average, 5-minute high, 7-day average, HRV status and personal
        baseline range. Low HRV relative to baseline often accompanies stress, illness or
        poor recovery."""
        start, end = await deps.range(start_date, end_date, days, default_days=7)
        items = await fetch_chunked(start, end, 28, api.hrv_summaries)
        summaries: list[Any] = []
        for item in items:
            if isinstance(item, dict) and isinstance(item.get("hrvSummaries"), list):
                summaries.extend(item["hrvSummaries"])
            elif isinstance(item, dict):
                summaries.append(item)
        rows = [
            compact(
                {
                    "date": s.get("calendarDate"),
                    "last_night_avg": s.get("lastNightAvg"),
                    "last_night_5min_high": s.get("lastNight5MinHigh"),
                    "weekly_avg": s.get("weeklyAvg"),
                    "status": s.get("status"),
                    "baseline": pick(s.get("baseline"), "lowUpper", "balancedLow", "balancedUpper"),
                    "feedback": s.get("feedbackPhrase"),
                }
            )
            for s in summaries
            if isinstance(s, dict)
        ]
        rows = [r for r in rows if len(r) > 1]
        summary = compact(
            {
                "period": f"{start} to {end}",
                "nights_with_data": len(rows),
                "avg_last_night_hrv": average([r.get("last_night_avg") for r in rows]),
            }
        )
        return render(rows, summary=summary, notes=["HRV values are in milliseconds (RMSSD)."])
