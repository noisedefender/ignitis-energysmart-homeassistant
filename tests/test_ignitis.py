"""The integration against a fake Ignitis server and a real (test) Home Assistant."""

from __future__ import annotations

from datetime import timedelta

import aiohttp
import pytest
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from homeassistant import config_entries, data_entry_flow
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.ignitis_energysmart.const import DOMAIN
from custom_components.ignitis_energysmart.coordinator import IgnitisCoordinator, _price

from .conftest import GARAGE, MAIN

# The recorder must exist before the hass object is made, so it is listed first.
pytestmark = pytest.mark.usefixtures("recorder_mock", "enable_custom_integrations")


async def start(hass, entry, freezer, now_utc, options=None):
    """Set the entry up at the fake 'now' and wait until everything is written."""
    freezer.move_to(now_utc)
    if options is not None:
        hass.config_entries.async_update_entry(entry, options=options)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await async_wait_recording_done(hass)


def sensor(hass, uoid, key):
    """The state of one sensor of one metering object (found by unique id)."""
    entity_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{uoid}_{key}")
    assert entity_id, f"no sensor {key} for {uoid}"
    state = hass.states.get(entity_id)
    assert state is not None
    return state


def number(hass, uoid, key):
    return float(sensor(hass, uoid, key).state)


async def stat_sums(hass, statistic_id, start, end):
    stats = await get_instance(hass).async_add_executor_job(
        statistics_during_period, hass, start, end, {statistic_id}, "hour", None, {"sum", "state"}
    )
    return stats.get(statistic_id, [])


async def test_time_zone_is_read_on_the_first_refresh(hass, entry, server, freezer, now_utc):
    """The zoneinfo file must not be read while the entry is being set up."""
    coordinator = IgnitisCoordinator(hass, entry)
    assert coordinator._tz is dt_util.DEFAULT_TIME_ZONE

    await start(hass, entry, freezer, now_utc)
    assert str(entry.runtime_data._tz) == "Europe/Vilnius"


# ---------------------------------------------------------------- readings and the split


async def test_values_and_day_night_split(hass, entry, server, freezer, now_utc):
    """Friday 27 Nov 2026, 12:00 local: one kWh per hour in the main house."""
    await start(hass, entry, freezer, now_utc)
    assert entry.state is ConfigEntryState.LOADED

    # Yesterday (Thursday): 16 day hours and 8 night hours.
    assert number(hass, MAIN, "consumption_yesterday") == pytest.approx(24.0)
    assert number(hass, MAIN, "day_tariff_yesterday") == pytest.approx(16.0)
    assert number(hass, MAIN, "night_tariff_yesterday") == pytest.approx(8.0)
    # Today: hours 00-11 are over; 07-11 are day (5 h), 00-06 night (7 h).
    assert number(hass, MAIN, "consumption_today") == pytest.approx(12.0)
    # Month: 26 full days + 12 hours = 636 h. Weekdays 2-6, 9-13, 16-20, 23-26 Nov = 19 days
    # (2 Nov is NOT a holiday) = 304 day hours, plus 5 day hours of today.
    assert number(hass, MAIN, "consumption_this_month") == pytest.approx(636.0)
    assert number(hass, MAIN, "day_tariff_this_month") == pytest.approx(309.0)
    assert number(hass, MAIN, "night_tariff_this_month") == pytest.approx(327.0)
    month = sensor(hass, MAIN, "consumption_this_month")
    assert month.attributes["days_counted"] == 27
    assert month.attributes["through"] == "2026-11-27"
    # The latest finished hour
    assert number(hass, MAIN, "consumption_last_hour") == pytest.approx(1.0)
    assert sensor(hass, MAIN, "data_until").state == "2026-11-27T10:00:00+00:00"

    # The second (tiny) object has its own numbers.
    assert number(hass, GARAGE, "consumption_yesterday") == pytest.approx(2.4)
    assert number(hass, GARAGE, "day_tariff_this_month") == pytest.approx(30.9)
    assert number(hass, GARAGE, "night_tariff_this_month") == pytest.approx(32.7)
    assert number(hass, GARAGE, "consumption_this_month") == pytest.approx(63.6)

    # The token goes into X-API-Key on every data request.
    data_calls = [c for c in server.mock.mock_calls if c[1].path.endswith(("data", "day"))]
    assert data_calls
    assert all(call[3].get("X-API-Key") == "tok-1" for call in data_calls)


async def test_statistics_for_the_energy_dashboard(hass, entry, server, freezer, now_utc):
    await start(hass, entry, freezer, now_utc)
    begin = dt_util.utc_from_timestamp(0)
    end = now_utc + timedelta(hours=1)
    total = await stat_sums(hass, f"{DOMAIN}:consumption_{MAIN}", begin, end)
    day = await stat_sums(hass, f"{DOMAIN}:consumption_day_{MAIN}", begin, end)
    night = await stat_sums(hass, f"{DOMAIN}:consumption_night_{MAIN}", begin, end)
    assert len(total) == len(day) == len(night) == 636
    assert total[-1]["sum"] == pytest.approx(636.0)
    assert day[-1]["sum"] == pytest.approx(309.0)
    assert night[-1]["sum"] == pytest.approx(327.0)
    # In every hour the two zones add up to the total, and one of them is zero.
    for t, d, n in zip(total, day, night, strict=True):
        assert d["state"] + n["state"] == pytest.approx(t["state"])
        assert min(d["state"], n["state"]) == 0
        assert d["sum"] + n["sum"] == pytest.approx(t["sum"])
    # Nothing is returned to the grid here, so no statistics for it.
    assert await stat_sums(hass, f"{DOMAIN}:return_{MAIN}", begin, end) == []


async def test_next_hour_adds_to_the_running_total(hass, entry, server, freezer, now_utc):
    await start(hass, entry, freezer, now_utc)
    server.usage_requests.clear()
    new_now = now_utc + timedelta(minutes=61)
    server.now_utc = new_now
    freezer.move_to(new_now)
    # The hourly timer itself belongs to Home Assistant; here we run the same refresh by hand.
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    await async_wait_recording_done(hass)

    # Only the last three days are read again (not the whole month).
    assert sorted(server.usage_requests) == sorted(
        [(uoid, d) for uoid in (MAIN, GARAGE) for d in ("2026-11-25", "2026-11-26", "2026-11-27")]
    )
    # One more hour, not a second copy of everything.
    assert number(hass, MAIN, "consumption_this_month") == pytest.approx(637.0)
    assert number(hass, MAIN, "consumption_today") == pytest.approx(13.0)
    assert number(hass, MAIN, "day_tariff_this_month") == pytest.approx(310.0)
    day = await stat_sums(hass, f"{DOMAIN}:consumption_day_{MAIN}", dt_util.utc_from_timestamp(0), new_now)
    assert day[-1]["sum"] == pytest.approx(310.0)


async def test_extra_night_date_changes_the_split(hass, entry, server, freezer, now_utc):
    """Yesterday (Thursday 26 Nov) declared a night day."""
    await start(hass, entry, freezer, now_utc, options={"extra_night_dates": "2026-11-26"})
    assert number(hass, MAIN, "day_tariff_yesterday") == pytest.approx(0.0)
    assert number(hass, MAIN, "night_tariff_yesterday") == pytest.approx(24.0)
    assert number(hass, MAIN, "day_tariff_this_month") == pytest.approx(309.0 - 16.0)


# ---------------------------------------------------------------- money (new in 0.4.0)


@pytest.mark.parametrize(
    "options",
    [
        {},
        {"day_price": 0.2},
        {"night_price": 0.1},
        {"day_price": "", "night_price": None},
    ],
)
async def test_no_money_without_both_prices(hass, entry, server, freezer, now_utc, options):
    await start(hass, entry, freezer, now_utc, options=options)
    assert sensor(hass, MAIN, "cost_yesterday").state == "unknown"
    assert sensor(hass, MAIN, "cost_this_month").state == "unknown"
    # The kWh numbers do not depend on prices.
    assert number(hass, MAIN, "consumption_this_month") == pytest.approx(636.0)


async def test_money_follows_the_zones(hass, entry, server, freezer, now_utc):
    await start(hass, entry, freezer, now_utc, options={"day_price": 0.2, "night_price": 0.1})
    # 16 day hours * 0.2 + 8 night hours * 0.1 = 4.00
    assert number(hass, MAIN, "cost_yesterday") == pytest.approx(4.0)
    # 309 * 0.2 + 327 * 0.1 = 94.50
    assert number(hass, MAIN, "cost_this_month") == pytest.approx(94.5)
    # The second object (0.1 kWh per hour): 1.6*0.2 + 0.8*0.1 = 0.40; 30.9*0.2 + 32.7*0.1 = 9.45
    assert number(hass, GARAGE, "cost_yesterday") == pytest.approx(0.4)
    assert number(hass, GARAGE, "cost_this_month") == pytest.approx(9.45)

    state = sensor(hass, MAIN, "cost_this_month")
    assert state.attributes["unit_of_measurement"] == "EUR"
    assert state.attributes["device_class"] == "monetary"


async def test_money_accepts_prices_saved_as_text_and_ignores_garbage(
    hass, entry, server, freezer, now_utc
):
    await start(hass, entry, freezer, now_utc, options={"day_price": "0,2".replace(",", "."), "night_price": "x"})
    assert sensor(hass, MAIN, "cost_this_month").state == "unknown"


def test_price_helper():
    assert _price(0.15) == 0.15
    assert _price("0.15") == 0.15
    assert _price(0) == 0.0
    assert _price(None) is None
    assert _price("") is None
    assert _price("abc") is None
    assert _price(-1) is None
    assert _price(True) is None
    assert _price([1]) is None


async def test_prices_are_set_and_cleared_in_configure(hass, entry, server, freezer, now_utc):
    await start(hass, entry, freezer, now_utc)
    assert sensor(hass, MAIN, "cost_this_month").state == "unknown"

    # Configure -> fill both prices
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is data_entry_flow.FlowResultType.FORM
    names = {str(key): key for key in result["data_schema"].schema}
    assert {"holidays_night", "extra_night_dates", "day_price", "night_price"} <= set(names)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"holidays_night": True, "extra_night_dates": "", "day_price": 0.2, "night_price": 0.1},
    )
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    await async_wait_recording_done(hass)
    assert entry.options["day_price"] == 0.2
    assert number(hass, MAIN, "cost_this_month") == pytest.approx(94.5)

    # The form shows the saved prices; clearing both fields removes the money again.
    result = await hass.config_entries.options.async_init(entry.entry_id)
    suggested = {
        str(key): key.description["suggested_value"]
        for key in result["data_schema"].schema
        if key.description and "suggested_value" in key.description
    }
    assert suggested["day_price"] == 0.2
    assert suggested["night_price"] == 0.1
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"holidays_night": True, "extra_night_dates": ""}
    )
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    await async_wait_recording_done(hass)
    assert "day_price" not in entry.options
    assert sensor(hass, MAIN, "cost_this_month").state == "unknown"


async def test_price_typed_in_cents_is_refused(hass, entry, server, freezer, now_utc):
    """18.5 (cents) instead of 0.185 (euro) must not be accepted silently."""
    await start(hass, entry, freezer, now_utc)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    with pytest.raises(data_entry_flow.InvalidData):
        await hass.config_entries.options.async_configure(
            result["flow_id"],
            {"holidays_night": True, "extra_night_dates": "", "day_price": 18.5, "night_price": 9.0},
        )
    with pytest.raises(data_entry_flow.InvalidData):
        await hass.config_entries.options.async_configure(
            result["flow_id"],
            {"holidays_night": True, "extra_night_dates": "", "day_price": -1, "night_price": 0.1},
        )


async def test_options_reject_bad_dates(hass, entry, server, freezer, now_utc):
    await start(hass, entry, freezer, now_utc)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"holidays_night": True, "extra_night_dates": "29.03.2027"}
    )
    assert result["type"] is data_entry_flow.FlowResultType.FORM
    assert result["errors"] == {"extra_night_dates": "invalid_dates"}


# ---------------------------------------------------------------- sign in and errors


async def test_config_flow_creates_the_entry(hass, server, freezer, now_utc):
    freezer.move_to(now_utc)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is data_entry_flow.FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_EMAIL: " me@example.com ", CONF_PASSWORD: "secret"}
    )
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_EMAIL: "me@example.com", CONF_PASSWORD: "secret"}
    await hass.async_block_till_done()
    await async_wait_recording_done(hass)

    # The same account cannot be added twice.
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_EMAIL: "me@example.com", CONF_PASSWORD: "secret"}
    )
    assert result["type"] is data_entry_flow.FlowResultType.ABORT
    assert result["reason"] == "already_configured"


@pytest.mark.parametrize(
    ("login_ok", "login_exc", "login_rate_limit", "error"),
    [
        (False, None, False, "invalid_auth"),
        (True, aiohttp.ClientConnectionError("down"), False, "cannot_connect"),
        # A rate limit while signing in is a temporary problem, not a wrong password.
        (True, None, True, "cannot_connect"),
    ],
)
async def test_config_flow_errors(hass, server, login_ok, login_exc, login_rate_limit, error):
    server.login_ok = login_ok
    server.login_exc = login_exc
    server.login_rate_limit = login_rate_limit
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_EMAIL: "me@example.com", CONF_PASSWORD: "bad"}
    )
    assert result["type"] is data_entry_flow.FlowResultType.FORM
    assert result["errors"] == {"base": error}


async def test_wrong_password_starts_reauth_and_new_password_fixes_it(
    hass, entry, server, freezer, now_utc
):
    freezer.move_to(now_utc)
    server.login_ok = False
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    flows = [f for f in hass.config_entries.flow.async_progress() if f["context"]["source"] == "reauth"]
    assert len(flows) == 1

    server.login_ok = True
    result = await hass.config_entries.flow.async_configure(flows[0]["flow_id"], {CONF_PASSWORD: "new-secret"})
    assert result["type"] is data_entry_flow.FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_PASSWORD] == "new-secret"
    await hass.async_block_till_done()
    await async_wait_recording_done(hass)
    assert entry.state is ConfigEntryState.LOADED


async def test_expired_token_is_renewed(hass, entry, server, freezer, now_utc):
    server.reject_token_once = True
    await start(hass, entry, freezer, now_utc)
    assert entry.state is ConfigEntryState.LOADED
    assert server.logins == 2
    assert number(hass, MAIN, "consumption_this_month") == pytest.approx(636.0)


async def test_security_filter_page_means_retry_later(hass, entry, server, freezer, now_utc):
    freezer.move_to(now_utc)
    server.reject_all = True
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_rate_limit_is_a_temporary_problem(hass, entry, server, freezer, now_utc):
    """HTTP 429 means 'wait', not 'wrong password': retry later, no reauth form."""
    freezer.move_to(now_utc)
    server.rate_limit = True
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert not [
        flow
        for flow in hass.config_entries.flow.async_progress()
        if flow["context"]["source"] == "reauth"
    ]
    assert server.logins == 1


async def test_temporary_403_renews_the_token_and_loads(hass, entry, server, freezer, now_utc):
    """A 403 from the firewall is retried with a new token instead of asking for a password."""
    server.block_once = True
    await start(hass, entry, freezer, now_utc)
    assert entry.state is ConfigEntryState.LOADED
    assert server.logins == 2
    assert number(hass, MAIN, "consumption_this_month") == pytest.approx(636.0)


async def test_a_key_refused_every_time_asks_for_a_new_password(
    hass, entry, server, freezer, now_utc
):
    """403 right after a fresh sign-in means the key itself is refused: reauth, not retry."""
    freezer.move_to(now_utc)
    server.block_all = True
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    flows = [
        flow
        for flow in hass.config_entries.flow.async_progress()
        if flow["context"]["source"] == "reauth"
    ]
    assert len(flows) == 1

    # While the server still refuses everything, the new password is not accepted yet:
    # the sign-in itself works, but the refused key is reported as an auth problem.
    result = await hass.config_entries.flow.async_configure(
        flows[0]["flow_id"], {CONF_PASSWORD: "new-secret"}
    )
    assert result["type"] is data_entry_flow.FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}

    server.block_all = False
    result = await hass.config_entries.flow.async_configure(
        flows[0]["flow_id"], {CONF_PASSWORD: "new-secret"}
    )
    assert result["type"] is data_entry_flow.FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_PASSWORD] == "new-secret"
    await hass.async_block_till_done()
    await async_wait_recording_done(hass)
    assert entry.state is ConfigEntryState.LOADED
