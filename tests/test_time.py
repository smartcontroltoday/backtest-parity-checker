from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from helpers import BROKER, HOUR, NEW_YORK, REAL, mt5
from parity import ParityError, load
from parity.timezones import Zone, season
from parity.zonescore import ZONES, score_zones


def test_broker_time_is_utc_plus_2_in_winter_and_plus_3_in_summer() -> None:
    assert BROKER.to_utc(datetime(2026, 1, 15, 12)) == datetime(2026, 1, 15, 10, tzinfo=UTC)  # noqa: DTZ001
    assert BROKER.to_utc(datetime(2026, 3, 16, 12)) == datetime(2026, 3, 16, 9, tzinfo=UTC)  # noqa: DTZ001


def test_skipped_and_repeated_times_are_refused() -> None:
    with pytest.raises(ParityError, match="does not exist"):
        NEW_YORK.to_utc(datetime(2026, 3, 8, 2, 30))  # noqa: DTZ001
    with pytest.raises(ParityError, match="happens twice"):
        NEW_YORK.to_utc(datetime(2026, 11, 1, 1, 30))  # noqa: DTZ001


@pytest.mark.parametrize("text", ["Mars/Base", "", "+03:00", "America/New_York+7", "UTC+03:75", "../etc/passwd"])
def test_bad_zone_names(text: str) -> None:
    with pytest.raises(ParityError, match="time zone"):
        Zone.parse(text)


def test_shift_may_be_negative() -> None:
    assert Zone.parse("UTC-05:30").to_utc(datetime(2026, 1, 1)) == datetime(2026, 1, 1, 5, 30, tzinfo=UTC)  # noqa: DTZ001


def test_seasons() -> None:
    days = [datetime(2026, 2, 1, tzinfo=UTC) + timedelta(days=n) for n in (0, 45, 90)]
    assert [season(d.date()) for d in days] == [
        "US winter, EU winter",
        "US summer, EU winter",
        "US summer, EU summer",
    ]


def test_screenshot_times_are_new_york_time() -> None:
    wall = load(REAL / "tradingview_transcription.csv", zone=Zone.parse("UTC")).trades
    possible, scores = score_zones(wall, mt5().trades, ZONES, HOUR)
    assert sum(possible.values()) == 96
    assert (scores[0].zone, scores[0].total) == ("America/New_York", 94)
    assert scores[1].total < 80  # no fixed offset fits winter and summer
