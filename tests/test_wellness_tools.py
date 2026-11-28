"""Daily health, stress, Body Battery, heart rate and SpO2 tools, called over MCP."""

import json
from datetime import UTC, datetime

import httpx
from fastmcp import Client
from freezegun import freeze_time

from tests.fake_garmin import FakeGarmin

DAILY_SUMMARY = "/usersummary-service/usersummary/daily"
DAILY_STRESS = "/usersummary-service/stats/stress/daily"


def stress_day(day: str, level: int, high_seconds: int = 0) -> dict:
    return {
        "calendarDate": day,
        "values": {
            "overallStressLevel": level,
            "highStressDuration": high_seconds,
            "mediumStressDuration": 3600,
            "lowStressDuration": 7200,
            "restStressDuration": 28800,
        },
    }


def serve_stress(garmin: FakeGarmin, levels: dict[str, int]) -> None:
    """Answer any stress range request with the days of `levels` that fall inside it."""

    def handler(request: httpx.Request) -> httpx.Response:
        start, end = request.url.path.rsplit("/", 2)[-2:]
        days = [stress_day(d, lvl) for d, lvl in sorted(levels.items()) if start <= d <= end]
        return httpx.Response(200, json=days)

    garmin.route(f"{DAILY_STRESS}/", handler)


@freeze_time("2026-11-27 23:30:00", tz_offset=0)
async def test_today_means_today_in_the_users_timezone(garmin, call_tool):
    # 23:30 UTC on the 27th is already the 28th in Berlin.
    garmin.route(DAILY_SUMMARY, {"calendarDate": "2026-11-28", "averageStressLevel": 30})

    await call_tool("get_daily_health")

    assert garmin.data_requests(DAILY_SUMMARY)[0].url.params["calendarDate"] == "2026-11-28"


async def test_daily_health_groups_stress_and_body_battery(garmin, call_tool):
    garmin.route(
        DAILY_SUMMARY,
        {
            "calendarDate": "2026-11-20",
            "userProfileId": 123,
            "includesWellnessData": True,
            "averageStressLevel": 42,
            "maxStressLevel": 91,
            "stressQualifier": "STRESSFUL",
            "highStressDuration": 5400,
            "restStressDuration": 25200,
            "bodyBatteryHighestValue": 88,
            "bodyBatteryLowestValue": 12,
            "bodyBatteryAtWakeTime": 80,
            "bodyBatteryActivityEventList": [
                {
                    "eventType": "SLEEP",
                    "eventStartTimeGmt": "2026-11-19T22:00:00.0",
                    "durationInMilliseconds": 27_000_000,
                    "bodyBatteryImpact": 60,
                    "shortFeedback": "RESTFUL_PERIOD",
                }
            ],
            "restingHeartRate": 52,
            "totalSteps": 9876,
        },
    )

    result = await call_tool("get_daily_health", date="2026-11-20")

    data = result["data"]
    assert data["stress"]["average"] == 42
    assert data["stress"]["qualifier"] == "STRESSFUL"
    assert data["stress"]["minutes"] == {"rest": 420, "high": 90}
    assert data["body_battery"]["highest"] == 88
    assert data["body_battery"]["events"] == [
        {
            "type": "SLEEP",
            "start_gmt": "2026-11-19T22:00:00.0",
            "duration_min": 450,
            "impact": 60,
            "feedback": "RESTFUL_PERIOD",
        }
    ]
    assert data["heart_rate"] == {"resting": 52}
    assert "userProfileId" not in json.dumps(result)


async def test_daily_health_says_when_nothing_has_synced(garmin, call_tool):
    garmin.route(DAILY_SUMMARY, {"calendarDate": "2026-11-20", "includesWellnessData": False})

    result = await call_tool("get_daily_health", date="2026-11-20")

    assert "synced" in result["notes"][0]


async def test_stress_over_two_months_is_fetched_in_garmins_28_day_chunks(garmin, call_tool):
    serve_stress(garmin, {"2026-09-01": 30, "2026-09-15": 55, "2026-10-01": 20, "2026-10-29": 35})

    result = await call_tool("get_stress", start_date="2026-09-01", end_date="2026-10-29")

    requested = [r.url.path.rsplit("/", 2)[-2:] for r in garmin.data_requests(DAILY_STRESS)]
    assert requested == [
        ["2026-09-01", "2026-09-28"],
        ["2026-09-29", "2026-10-26"],
        ["2026-10-27", "2026-10-29"],
    ]
    assert [row["date"] for row in result["data"]] == [
        "2026-09-01",
        "2026-09-15",
        "2026-10-01",
        "2026-10-29",
    ]
    assert result["summary"]["most_stressful_day"] == {"date": "2026-09-15", "stress_level": 55}
    assert result["summary"]["least_stressful_day"] == {"date": "2026-10-01", "stress_level": 20}
    assert result["summary"]["average_stress_level"] == 35.0
    assert result["data"][0]["medium_minutes"] == 60


async def test_days_without_stress_data_are_left_out(garmin, call_tool):
    garmin.route(
        f"{DAILY_STRESS}/2026-11-19/2026-11-20",
        [stress_day("2026-11-19", -1), stress_day("2026-11-20", 25)],
    )

    result = await call_tool("get_stress", start_date="2026-11-19", end_date="2026-11-20")

    assert [row["date"] for row in result["data"]] == ["2026-11-20"]


async def test_body_battery_levels_are_read_from_garmins_column_layout(garmin, call_tool):
    six_am_berlin = int(datetime(2026, 11, 20, 5, 0, tzinfo=UTC).timestamp() * 1000)
    garmin.route(
        "/wellness-service/wellness/bodyBattery/reports/daily",
        [
            {
                "date": "2026-11-20",
                "charged": 55,
                "drained": 61,
                "bodyBatteryValueDescriptorDTOList": [
                    {
                        "bodyBatteryValueDescriptorIndex": 0,
                        "bodyBatteryValueDescriptorKey": "timestamp",
                    },
                    {
                        "bodyBatteryValueDescriptorIndex": 1,
                        "bodyBatteryValueDescriptorKey": "lowest",
                    },
                    {
                        "bodyBatteryValueDescriptorIndex": 2,
                        "bodyBatteryValueDescriptorKey": "highest",
                    },
                ],
                "bodyBatteryValuesArray": [[six_am_berlin, 70, 85]],
                "endOfDayBodyBatteryDynamicFeedbackEvent": {"feedbackShortType": "NEED_REST"},
            }
        ],
    )

    result = await call_tool("get_body_battery", end_date="2026-11-20")

    request = garmin.data_requests("/wellness-service")[0]
    assert request.url.params["chunks"] == "6"
    day = result["data"][0]
    assert day["levels"] == [{"timestamp": "2026-11-20T06:00", "lowest": 70, "highest": 85}]
    assert day["feedback"] == {"feedbackShortType": "NEED_REST"}


async def test_body_battery_refuses_more_than_31_days(call_tool):
    error = await call_tool.error("get_body_battery", days=40)

    assert "maximum is 31" in error


async def test_heart_rate_is_summarised_per_local_hour(garmin, call_tool):
    def at(hour: int, minute: int) -> int:
        return int(datetime(2026, 11, 20, hour, minute, tzinfo=UTC).timestamp() * 1000)

    garmin.route(
        "/wellness-service/wellness/dailyHeartRate",
        {
            "restingHeartRate": 50,
            "maxHeartRate": 150,
            "heartRateValueDescriptors": [
                {"index": 0, "key": "timestamp"},
                {"index": 1, "key": "heartrate"},
            ],
            "heartRateValues": [[at(7, 0), 60], [at(7, 30), 80], [at(8, 0), 100], [at(8, 2), None]],
        },
    )

    result = await call_tool("get_heart_rate", date="2026-11-20")

    assert result["data"]["hourly"] == [
        {"hour": "2026-11-20T08:00", "avg": 70, "min": 60, "max": 80},
        {"hour": "2026-11-20T09:00", "avg": 100, "min": 100, "max": 100},
    ]


async def test_garmin_outage_becomes_a_readable_tool_error(garmin, call_tool):
    garmin.route(DAILY_SUMMARY, httpx.Response(500))

    error = await call_tool.error("get_daily_health", date="2026-11-20")

    assert "Garmin's servers returned an error" in error


async def test_invalid_dates_are_explained(call_tool):
    error = await call_tool.error("get_daily_health", date="last tuesday")

    assert "YYYY-MM-DD" in error


async def test_health_trends_summarise_a_range(garmin, call_tool):
    garmin.route(
        "/usersummary-service/v2/dailysummaries",
        {
            "data": [
                {
                    "calendarDate": "2026-11-19",
                    "stress": {"avgLevel": 30, "highStressDurationInMillis": 600_000},
                    "bodyBattery": {"maxValue": 90, "minValue": 20},
                    "heartRate": {"restingValue": 50},
                    "movement": {"steps": {"value": 8000}},
                },
                {
                    "calendarDate": "2026-11-20",
                    "stress": {"avgLevel": 40},
                    "bodyBattery": {"maxValue": 70, "minValue": 10},
                    "heartRate": {"restingValue": 54},
                    "movement": {"steps": {"value": 12000}},
                },
            ]
        },
    )

    result = await call_tool("get_health_trends", start_date="2026-11-19", end_date="2026-11-20")

    assert result["data"][0]["high_stress_min"] == 10
    assert result["summary"]["avg_stress"] == 35.0
    assert result["summary"]["avg_resting_hr"] == 52.0
    assert result["summary"]["avg_steps"] == 10000.0


async def test_timezone_comes_from_the_garmin_account_when_not_configured(garmin):
    from garmin_connect_mcp.api import PersonalApiClient
    from garmin_connect_mcp.server import create_server
    from tests.fake_garmin import VALID_KEY

    garmin.route("/userprofile-service/userprofile/settings", {"timeZone": "Pacific/Auckland"})
    garmin.route(DAILY_SUMMARY, {"calendarDate": "x"})
    api = PersonalApiClient(VALID_KEY, transport=garmin.transport())
    server = create_server(api)

    with freeze_time("2026-11-27 12:00:00"):  # already the 28th in Auckland
        async with Client(server) as client:
            await client.call_tool("get_daily_health", {})
            await client.call_tool("get_daily_health", {})

    days = [r.url.params["calendarDate"] for r in garmin.data_requests(DAILY_SUMMARY)]
    assert days == ["2026-11-28", "2026-11-28"]
    assert len(garmin.data_requests("/userprofile-service")) == 1
    await api.aclose()


async def test_today_resource_returns_the_daily_snapshot(garmin, server):
    garmin.route(DAILY_SUMMARY, {"calendarDate": "2026-11-20", "averageStressLevel": 33})

    async with Client(server) as client:
        contents = await client.read_resource("garmin://health/today")

    assert json.loads(contents[0].text)["data"]["stress"]["average"] == 33  # type: ignore[union-attr]
