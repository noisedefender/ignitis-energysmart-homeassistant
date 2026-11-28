"""Constants for the Ignitis EnergySmart integration."""

from __future__ import annotations

from datetime import timedelta
import logging

DOMAIN = "ignitis_energysmart"
LOGGER = logging.getLogger(__package__)

# Server used by the official EnergySmart app.
API_BASE_URL = "https://energy-smart-api.ignitis.lt/api"
# The server sends local Lithuanian time without any time zone mark.
API_TIME_ZONE = "Europe/Vilnius"
USER_AGENT = "HomeAssistant-IgnitisEnergySmart/0.4.0"

# How often Home Assistant asks the server for new data.
UPDATE_INTERVAL = timedelta(minutes=60)
# First run: how many days of hourly history to import (today included).
INITIAL_HISTORY_DAYS = 14
# Every later run: re-read this many last days (data arrives late or gets corrected).
LOOKBACK_DAYS = 3
# If Home Assistant was switched off for a long time, catch up at most this many days.
MAX_CATCHUP_DAYS = 60

# Options (Configure button of the integration).
CONF_HOLIDAYS_NIGHT = "holidays_night"
CONF_EXTRA_NIGHT_DATES = "extra_night_dates"
# Price of one kWh (EUR, all taxes included) in each tariff zone. Both are optional.
CONF_DAY_PRICE = "day_price"
CONF_NIGHT_PRICE = "night_price"
