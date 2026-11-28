"""Day and night zones of a two-zone electricity meter (Lithuania, ESO rules).

Day   = Monday to Friday, 07:00-23:00 winter time.
Night = every other hour: weekday nights, all of Saturday and Sunday and, by the
        owner's rule, public holidays.

The zones are fixed in winter time (UTC+2) all year round: in summer the same
hours are 08:00-24:00 on the clock.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

TARIFF_TZ = timezone(timedelta(hours=2))
DAY_FROM_HOUR = 7
DAY_TO_HOUR = 23
# Public holidays named in the ESO tariff rules (fixed dates): (month, day).
PUBLIC_HOLIDAYS = (
    (1, 1),
    (2, 16),
    (3, 11),
    (5, 1),
    (6, 24),
    (7, 6),
    (8, 15),
    (11, 1),
    (12, 24),
    (12, 25),
    (12, 26),
)


def parse_extra_dates(text: str) -> set[date]:
    """Read '2027-03-29, 2028-04-17' into dates. Raises ValueError on a bad item."""
    result: set[date] = set()
    for item in text.replace(";", ",").replace("\n", ",").split(","):
        item = item.strip()
        if item:
            result.add(date.fromisoformat(item))
    return result


def is_night(
    start: datetime,
    *,
    holidays_as_night: bool = True,
    extra_night_dates: frozenset[date] | set[date] = frozenset(),
) -> bool:
    """True when the hour that begins at `start` (timezone-aware) is billed as night."""
    local = start.astimezone(TARIFF_TZ)
    if local.weekday() >= 5:
        return True
    day = local.date()
    if day in extra_night_dates:
        return True
    if holidays_as_night and (day.month, day.day) in PUBLIC_HOLIDAYS:
        return True
    return not DAY_FROM_HOUR <= local.hour < DAY_TO_HOUR
