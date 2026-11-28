"""Date arguments as the tools interpret them."""

from datetime import date

import pytest

from garmin_connect_mcp.dates import DateError, chunk_range, resolve_range

TODAY = date(2026, 11, 28)


def test_days_count_back_from_the_end_date_inclusively():
    assert resolve_range(None, "2026-11-20", 7, TODAY) == (date(2026, 11, 14), date(2026, 11, 20))


def test_defaults_end_today():
    assert resolve_range(None, None, None, TODAY, default_days=1) == (TODAY, TODAY)


def test_relative_words_are_understood():
    assert resolve_range("yesterday", "today", None, TODAY) == (date(2026, 11, 27), TODAY)


def test_start_after_end_is_rejected():
    with pytest.raises(DateError, match="after end date"):
        resolve_range("2026-11-20", "2026-11-10", None, TODAY)


def test_ranges_longer_than_allowed_are_rejected():
    with pytest.raises(DateError, match="maximum is 31"):
        resolve_range(None, None, 32, TODAY, max_days=31)


def test_chunks_cover_the_range_without_gaps_or_overlap():
    chunks = chunk_range(date(2026, 1, 1), date(2026, 3, 1), 28)

    assert chunks == [
        (date(2026, 1, 1), date(2026, 1, 28)),
        (date(2026, 1, 29), date(2026, 2, 25)),
        (date(2026, 2, 26), date(2026, 3, 1)),
    ]
