"""Sleep, HRV, activity, fitness and profile tools, called over MCP."""

import httpx

SLEEP = "/sleep-service/sleep/dailySleep"
ACTIVITY_SEARCH = "/activitylist-service/activities/search/activities"


async def test_sleep_reports_stages_scores_and_sleep_stress(garmin, call_tool):
    garmin.route(
        SLEEP,
        {
            "calendarDate": "2026-11-20",
            "sleepTimeSeconds": 27000,
            "deepSleepSeconds": 5400,
            "remSleepSeconds": 6000,
            "lightSleepSeconds": 15600,
            "awakeSleepSeconds": 900,
            "sleepStartTimestampGMT": "2026-11-19T22:10:00.0",
            "sleepStartTimestampLocal": "2026-11-19T23:10:00.0",
            "avgSleepStress": 14.5,
            "sleepScores": {
                "overall": {"value": 81, "qualifierKey": "GOOD", "optimalStart": 80},
                "remPercentage": {"value": 22, "qualifierKey": "EXCELLENT"},
            },
            "sleepNeed": {"baseline": 480, "actual": 500, "feedback": "INCREASED", "deviceId": 9},
        },
    )

    result = await call_tool("get_sleep", date="2026-11-20")

    night = result["data"]
    assert garmin.data_requests(SLEEP)[0].url.params["date"] == "2026-11-20"
    assert night["sleep_minutes"] == 450
    assert night["stages_minutes"] == {"deep": 90, "light": 260, "rem": 100, "awake": 15}
    assert night["scores"]["overall"] == {"value": 81, "qualifierKey": "GOOD"}
    assert night["avg_sleep_stress"] == 14.5
    assert night["sleep_need"] == {"baseline": 480, "actual": 500, "feedback": "INCREASED"}
    assert night["start_local"] == "2026-11-19T23:10:00.0"
    assert "sleepStartTimestampGMT" not in str(result)


async def test_a_night_without_sleep_data_is_reported_plainly(garmin, call_tool):
    garmin.route(SLEEP, {"calendarDate": "2026-11-20", "sleepTimeSeconds": None})

    result = await call_tool("get_sleep", date="2026-11-20")

    assert result["notes"] == ["No sleep recorded for this night."]


async def test_sleep_trends_average_over_the_nights_with_data(garmin, call_tool):
    garmin.route(
        "/sleep-service/sleep/dailySleepSummariesByDate",
        [
            {
                "calendarDate": "2026-11-19",
                "sleepTimeSeconds": 25200,
                "sleepScores": {"overall": {"value": 70}},
            },
            {
                "calendarDate": "2026-11-20",
                "sleepTimeSeconds": 28800,
                "sleepScores": {"overall": {"value": 90}},
            },
            {"calendarDate": "2026-11-21"},
        ],
    )

    result = await call_tool("get_sleep_trends", start_date="2026-11-19", end_date="2026-11-21")

    assert result["summary"]["nights_with_data"] == 2
    assert result["summary"]["avg_sleep_minutes"] == 450
    assert result["summary"]["avg_score"] == 80.0


async def test_hrv_lists_each_night_against_its_baseline(garmin, call_tool):
    garmin.route(
        "/hrv-service/hrv/daily/2026-11-14/2026-11-20",
        {
            "userProfilePk": 1,
            "hrvSummaries": [
                {
                    "calendarDate": "2026-11-20",
                    "lastNightAvg": 38,
                    "weeklyAvg": 45,
                    "status": "UNBALANCED",
                    "baseline": {"lowUpper": 35, "balancedLow": 41, "balancedUpper": 52},
                }
            ],
        },
    )

    result = await call_tool("get_hrv", end_date="2026-11-20", days=7)

    assert result["data"] == [
        {
            "date": "2026-11-20",
            "last_night_avg": 38,
            "weekly_avg": 45,
            "status": "UNBALANCED",
            "baseline": {"lowUpper": 35, "balancedLow": 41, "balancedUpper": 52},
        }
    ]


async def test_activities_are_filtered_and_paged(garmin, call_tool):
    garmin.route(
        ACTIVITY_SEARCH,
        [
            {
                "activityId": 101,
                "activityName": "Morning Run",
                "activityType": {"typeKey": "running"},
                "startTimeLocal": "2026-11-20 07:00:00",
                "startTimeGMT": "2026-11-20 06:00:00",
                "duration": 1800.0,
                "distance": 5000.0,
                "averageHR": 150,
                "avgStress": 48,
                "differenceBodyBattery": -12,
                "ownerFullName": "Someone",
            },
            {"activityId": 102, "activityType": {"typeKey": "running"}, "duration": 600.0},
        ],
    )

    result = await call_tool(
        "list_activities", start_date="2026-11-01", activity_type="running", limit=2
    )

    params = dict(garmin.data_requests(ACTIVITY_SEARCH)[0].url.params)
    assert params == {
        "start": "0",
        "limit": "2",
        "startDate": "2026-11-01",
        "activityType": "running",
    }
    first = result["data"][0]
    assert first == {
        "id": 101,
        "name": "Morning Run",
        "type": "running",
        "start_local": "2026-11-20 07:00:00",
        "duration_min": 30.0,
        "distance_km": 5.0,
        "avg_hr": 150,
        "avg_stress": 48,
        "body_battery_change": -12,
    }
    assert result["summary"] == {"returned": 2, "next_offset": 2}


async def test_activity_detail_flattens_type_and_drops_internal_fields(garmin, call_tool):
    garmin.route(
        "/activity-service/activity/101",
        {
            "activityId": 101,
            "activityName": "Morning Run",
            "userProfileId": 5,
            "activityTypeDTO": {"typeId": 1, "typeKey": "running", "parentTypeId": 17},
            "metadataDTO": {"lots": "of internals"},
            "summaryDTO": {"distance": 5000.0, "averageHR": 150, "minTemperature": None},
        },
    )

    result = await call_tool("get_activity", activity_id=101)

    assert result["data"] == {
        "activityId": 101,
        "activityName": "Morning Run",
        "summaryDTO": {"distance": 5000.0, "averageHR": 150},
        "activityType": "running",
    }


async def test_unknown_activity_is_reported_as_not_found(garmin, call_tool):
    garmin.route("/activity-service/activity/999", httpx.Response(404))

    result = await call_tool("get_activity", activity_id=999)

    assert result["notes"] == ["Activity not found."]


async def test_fitness_keeps_only_vo2_max_changes(garmin, call_tool):
    def vo2(day: str, value: float) -> dict:
        return {"generic": {"calendarDate": day, "vo2MaxPreciseValue": value}}

    garmin.route(
        "/metrics-service/metrics/maxmet/daily/",
        [vo2("2026-11-18", 48.1), vo2("2026-11-19", 48.1), vo2("2026-11-20", 48.6)],
    )
    garmin.route(
        "/fitnessage-service/fitnessage/v2/2026-11-20",
        [{"chronologicalAge": 40, "fitnessAge": 33.5}],
    )

    result = await call_tool("get_fitness", start_date="2026-11-18", end_date="2026-11-20")

    assert result["data"]["vo2_max"] == {
        "running/general": [
            {"date": "2026-11-18", "vo2_max": 48.1},
            {"date": "2026-11-20", "vo2_max": 48.6},
        ]
    }
    assert result["data"]["fitness_age"] == {"chronologicalAge": 40, "fitnessAge": 33.5}


async def test_profile_combines_settings_and_heart_rate_zones(garmin, call_tool):
    garmin.route(
        "/userprofile-service/userprofile/settings",
        {"timeZone": "Europe/Berlin", "measurementSystem": "metric", "displayName": "abc"},
    )
    garmin.route(
        "/biometric-service/heartRateZones/v2",
        [{"sport": "DEFAULT", "zone1Floor": 100, "zone5Floor": 170}],
    )

    result = await call_tool("get_profile")

    assert result["data"] == {
        "settings": {"timeZone": "Europe/Berlin", "measurementSystem": "metric"},
        "heart_rate_zones": [{"sport": "DEFAULT", "zone1Floor": 100, "zone5Floor": 170}],
    }
