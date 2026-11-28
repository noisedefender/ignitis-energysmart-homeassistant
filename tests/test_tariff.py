"""Day and night zones (pure functions, no Home Assistant needed)."""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from custom_components.ignitis_energysmart.tariff import is_night, parse_extra_dates

VILNIUS = ZoneInfo("Europe/Vilnius")


def local(year, month, day, hour, minute=0):
    return datetime(year, month, day, hour, minute, tzinfo=VILNIUS)


@pytest.mark.parametrize(
    ("moment", "night"),
    [
        (local(2026, 11, 25, 6, 59), True),  # Wednesday, winter, just before 07:00
        (local(2026, 11, 25, 7, 0), False),
        (local(2026, 11, 25, 22, 59), False),
        (local(2026, 11, 25, 23, 0), True),
        (local(2026, 11, 25, 0, 0), True),
        # Summer: the zone is fixed in winter time, so the clock shows 08:00-24:00.
        (local(2026, 7, 15, 7, 30), True),
        (local(2026, 7, 15, 8, 0), False),
        (local(2026, 7, 15, 23, 59), False),
        (local(2026, 7, 16, 0, 0), True),
        # Weekend: night all day
        (local(2026, 11, 28, 12, 0), True),  # Saturday
        (local(2026, 11, 29, 12, 0), True),  # Sunday
        # 2 November is not in the list, Monday daytime stays day
        (local(2026, 11, 2, 12, 0), False),
    ],
)
def test_zones(moment, night):
    assert is_night(moment) is night


@pytest.mark.parametrize(
    "holiday",
    [(2026, 1, 1), (2026, 2, 16), (2026, 3, 11), (2026, 5, 1), (2026, 6, 24), (2026, 7, 6),
     (2026, 8, 15), (2026, 12, 24), (2026, 12, 25), (2026, 12, 26)],
)
def test_holidays_are_night_at_noon(holiday):
    assert is_night(local(*holiday, 12, 0)) is True
    assert is_night(local(*holiday, 12, 0), holidays_as_night=False) is (
        date(*holiday).weekday() >= 5
    )


def test_extra_night_date_and_parser():
    easter_monday = local(2027, 3, 29, 12, 0)
    assert is_night(easter_monday) is False
    assert is_night(easter_monday, extra_night_dates=frozenset({date(2027, 3, 29)})) is True
    assert parse_extra_dates("2027-03-29, 2028-04-17;\n2029-04-02") == {
        date(2027, 3, 29),
        date(2028, 4, 17),
        date(2029, 4, 2),
    }
    assert parse_extra_dates("") == set()
    with pytest.raises(ValueError):
        parse_extra_dates("29.03.2027")
