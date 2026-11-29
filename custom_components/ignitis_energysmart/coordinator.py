"""Asks the server for data and writes hourly energy statistics."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    get_last_statistics,
    statistics_during_period,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD, UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import EnergyConverter

from .api import (
    HourlyReading,
    IgnitisApi,
    IgnitisApiError,
    IgnitisAuthError,
    IgnitisConnectionError,
    MeteringObject,
    parse_hourly,
    parse_objects,
)
from .const import (
    API_TIME_ZONE,
    CONF_DAY_PRICE,
    CONF_EXTRA_NIGHT_DATES,
    CONF_HOLIDAYS_NIGHT,
    CONF_NIGHT_PRICE,
    DOMAIN,
    INITIAL_HISTORY_DAYS,
    LOGGER,
    LOOKBACK_DAYS,
    MAX_CATCHUP_DAYS,
    UPDATE_INTERVAL,
)
from .tariff import is_night, parse_extra_dates

type IgnitisConfigEntry = ConfigEntry[IgnitisCoordinator]


@dataclass(slots=True)
class ObjectSnapshot:
    """What the sensors show for one metering object."""

    uoid: int
    name: str
    yesterday_kwh: float | None
    today_kwh: float | None
    latest_hour_kwh: float | None
    latest_hour_start: datetime | None
    data_until: datetime | None
    month_kwh: float | None = None
    month_days: int = 0
    month_through: str | None = None
    yesterday_day_kwh: float | None = None
    yesterday_night_kwh: float | None = None
    month_day_kwh: float | None = None
    month_night_kwh: float | None = None
    yesterday_cost: float | None = None
    month_cost: float | None = None


def _price(value: object) -> float | None:
    """A price from the options as a number (None when empty or not a number)."""
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    try:
        price = float(value)
    except ValueError:
        return None
    return price if price >= 0 else None


class IgnitisCoordinator(DataUpdateCoordinator[dict[int, ObjectSnapshot]]):
    """Fetches the data once an hour for all metering objects of the account."""

    config_entry: IgnitisConfigEntry

    def __init__(self, hass: HomeAssistant, entry: IgnitisConfigEntry) -> None:
        """Set up the coordinator."""
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self.api = IgnitisApi(
            async_get_clientsession(hass),
            entry.data[CONF_EMAIL],
            entry.data[CONF_PASSWORD],
        )
        # The server time zone is read from disk, so it is resolved on the first
        # refresh (_async_setup) instead of here, where it would block the event loop.
        self._tz = dt_util.DEFAULT_TIME_ZONE
        # Day and night kWh of every day of the current month, kept in memory.
        self._day_totals: dict[int, dict[date, tuple[float, float]]] = {}
        self._month_loaded: set[int] = set()
        # Price of one kWh in each zone (None = not set; then no money is shown).
        self._day_price: float | None = _price(entry.options.get(CONF_DAY_PRICE))
        self._night_price: float | None = _price(entry.options.get(CONF_NIGHT_PRICE))
        # Tariff zones: public holidays (and extra dates) count as night.
        self._holidays_night: bool = entry.options.get(CONF_HOLIDAYS_NIGHT, True)
        try:
            self._extra_night = frozenset(
                parse_extra_dates(entry.options.get(CONF_EXTRA_NIGHT_DATES) or "")
            )
        except ValueError:
            LOGGER.warning("Ignoring invalid extra night dates in the options")
            self._extra_night = frozenset()

    async def _async_setup(self) -> None:
        """Resolve the server time zone once, away from the event loop."""
        tz = await dt_util.async_get_time_zone(API_TIME_ZONE)
        self._tz = tz or dt_util.DEFAULT_TIME_ZONE

    def _cost(self, day_kwh: float | None, night_kwh: float | None) -> float | None:
        """Money for the given day and night kWh; None unless both prices are set."""
        if (
            self._day_price is None
            or self._night_price is None
            or day_kwh is None
            or night_kwh is None
        ):
            return None
        return round(day_kwh * self._day_price + night_kwh * self._night_price, 2)

    async def _async_update_data(self) -> dict[int, ObjectSnapshot]:
        try:
            objects = parse_objects(await self.api.async_get_user())
            if not objects:
                # The saved token may have expired without the server saying so:
                # sign in once more before giving up.
                await self.api.async_login()
                objects = parse_objects(await self.api.async_get_user())
            if not objects:
                raise UpdateFailed("The account has no metering objects")
            snapshots: dict[int, ObjectSnapshot] = {}
            for obj in objects:
                try:
                    snapshots[obj.uoid] = await self._async_update_object(obj)
                except IgnitisApiError as err:
                    LOGGER.warning("No data for object %s: %s", obj.name, err)
        except IgnitisAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except (IgnitisConnectionError, IgnitisApiError) as err:
            raise UpdateFailed(str(err)) from err
        if not snapshots:
            raise UpdateFailed("The server gave no data for any object")
        return snapshots

    async def _async_update_object(self, obj: MeteringObject) -> ObjectSnapshot:
        consumption_id = f"{DOMAIN}:consumption_{obj.uoid}"
        return_id = f"{DOMAIN}:return_{obj.uoid}"
        recorder = get_instance(self.hass)

        last = await recorder.async_add_executor_job(
            get_last_statistics, self.hass, 1, consumption_id, True, set()
        )
        today = dt_util.now(self._tz).date()
        month_first = today.replace(day=1)
        if last and last.get(consumption_id):
            last_day = (
                dt_util.utc_from_timestamp(last[consumption_id][0]["start"])
                .astimezone(self._tz)
                .date()
            )
            first_day = min(today - timedelta(days=LOOKBACK_DAYS - 1), last_day)
            first_day = max(first_day, today - timedelta(days=MAX_CATCHUP_DAYS))
        else:
            first_day = today - timedelta(days=INITIAL_HISTORY_DAYS - 1)

        if obj.uoid not in self._month_loaded:
            # First run since Home Assistant started: read the whole current month once.
            first_day = min(first_day, month_first)

        readings, fetched_days = await self._async_fetch_readings(obj, first_day, today)
        # Only whole hours that are really over.
        now = dt_util.utcnow()
        readings = [r for r in readings if r.start + timedelta(hours=1) <= now]

        night = {
            r.start: is_night(
                r.start,
                holidays_as_night=self._holidays_night,
                extra_night_dates=self._extra_night,
            )
            for r in readings
        }

        if readings:
            await self._async_import(
                consumption_id,
                f"Ignitis {obj.name} consumption",
                [(r.start, r.consumed) for r in readings],
            )
            # The same hours split by tariff zone (the other zone gets 0 for the hour).
            await self._async_import(
                f"{DOMAIN}:consumption_day_{obj.uoid}",
                f"Ignitis {obj.name} consumption (day)",
                [(r.start, 0.0 if night[r.start] else r.consumed) for r in readings],
            )
            await self._async_import(
                f"{DOMAIN}:consumption_night_{obj.uoid}",
                f"Ignitis {obj.name} consumption (night)",
                [(r.start, r.consumed if night[r.start] else 0.0) for r in readings],
            )
            last_return = await recorder.async_add_executor_job(
                get_last_statistics, self.hass, 1, return_id, True, set()
            )
            if last_return.get(return_id) or any(r.supplied > 0 for r in readings):
                await self._async_import(
                    return_id,
                    f"Ignitis {obj.name} returned to grid",
                    [(r.start, r.supplied) for r in readings],
                )

        # Day and night kWh per day; the month total is the sum of the days of this month.
        totals = self._day_totals.setdefault(obj.uoid, {})
        for day in fetched_days:
            totals.pop(day, None)
        for reading in readings:
            day = reading.start.astimezone(self._tz).date()
            day_kwh, night_kwh = totals.get(day, (0.0, 0.0))
            if night[reading.start]:
                totals[day] = (day_kwh, night_kwh + reading.consumed)
            else:
                totals[day] = (day_kwh + reading.consumed, night_kwh)
        for day in [d for d in totals if d < month_first]:
            del totals[day]
        self._month_loaded.add(obj.uoid)
        month_day = sum(d for d, _ in totals.values())
        month_night = sum(n for _, n in totals.values())

        yesterday = today - timedelta(days=1)

        def split_for(day) -> tuple[float | None, float | None, float | None]:
            """Total, day and night kWh of one local day (None when there is no data)."""
            chosen = [r for r in readings if r.start.astimezone(self._tz).date() == day]
            if not chosen:
                return None, None, None
            day_kwh = sum(r.consumed for r in chosen if not night[r.start])
            night_kwh = sum(r.consumed for r in chosen if night[r.start])
            return round(day_kwh + night_kwh, 3), round(day_kwh, 3), round(night_kwh, 3)

        yesterday_total, yesterday_day, yesterday_night = split_for(yesterday)
        today_total = split_for(today)[0]

        latest = readings[-1] if readings else None
        return ObjectSnapshot(
            uoid=obj.uoid,
            name=obj.name,
            yesterday_kwh=yesterday_total,
            today_kwh=today_total,
            latest_hour_kwh=latest.consumed if latest else None,
            latest_hour_start=latest.start if latest else None,
            data_until=latest.start + timedelta(hours=1) if latest else None,
            month_kwh=round(month_day + month_night, 3) if totals else None,
            month_days=len(totals),
            month_through=max(totals).isoformat() if totals else None,
            yesterday_day_kwh=yesterday_day,
            yesterday_night_kwh=yesterday_night,
            month_day_kwh=round(month_day, 3) if totals else None,
            month_night_kwh=round(month_night, 3) if totals else None,
            yesterday_cost=self._cost(yesterday_day, yesterday_night),
            month_cost=self._cost(month_day, month_night) if totals else None,
        )

    async def _async_fetch_readings(
        self, obj: MeteringObject, first_day: date, last_day: date
    ) -> tuple[list[HourlyReading], set[date]]:
        """Read one request per day (the server gives hourly data per day).

        Returns the readings and the days that were read without an error.
        """
        readings: dict[datetime, HourlyReading] = {}
        fetched: set[date] = set()
        days = (last_day - first_day).days + 1
        errors = 0
        for offset in range(days):
            day = first_day + timedelta(days=offset)
            try:
                payload = await self.api.async_get_day(obj.uoid, day)
            except IgnitisApiError as err:
                errors += 1
                LOGGER.debug("No usage for %s on %s: %s", obj.uoid, day, err)
                if errors == days:
                    raise
                continue
            fetched.add(day)
            for reading in parse_hourly(payload, self._tz):
                readings[reading.start] = reading
        return sorted(readings.values(), key=lambda reading: reading.start), fetched

    async def _async_import(
        self,
        statistic_id: str,
        name: str,
        values: list[tuple[datetime, float]],
    ) -> None:
        """Write hourly values as a running total (what the Energy dashboard needs).

        The total continues from the last saved hour before the first new value,
        and every hour from there on is written again, so corrected data is fixed.
        """
        total = await self._async_sum_before(statistic_id, values[0][0])
        statistics: list[StatisticData] = []
        for start, value in values:
            total += value
            statistics.append(StatisticData(start=start, state=value, sum=total))
        metadata = StatisticMetaData(
            mean_type=StatisticMeanType.NONE,
            has_sum=True,
            name=name,
            source=DOMAIN,
            statistic_id=statistic_id,
            unit_class=EnergyConverter.UNIT_CLASS,
            unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        )
        LOGGER.debug("Writing %s hours to %s", len(statistics), statistic_id)
        async_add_external_statistics(self.hass, metadata, statistics)

    async def _async_sum_before(self, statistic_id: str, before: datetime) -> float:
        """Running total saved for the last hour before `before` (0 if none)."""
        recorder = get_instance(self.hass)
        far_back = before - timedelta(days=MAX_CATCHUP_DAYS + INITIAL_HISTORY_DAYS)
        for start in (before - timedelta(hours=1), far_back):
            stats = await recorder.async_add_executor_job(
                statistics_during_period,
                self.hass,
                start,
                before,
                {statistic_id},
                "hour",
                None,
                {"sum"},
            )
            rows = stats.get(statistic_id)
            if rows:
                return float(rows[-1].get("sum") or 0.0)
        return 0.0
