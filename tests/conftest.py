"""Shared fixtures: a fake Ignitis server and a config entry."""

from __future__ import annotations

from datetime import date, datetime, timedelta
import re
from zoneinfo import ZoneInfo

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.helpers.json import json_dumps

from custom_components.ignitis_energysmart.const import DOMAIN

BASE = "https://energy-smart-api.ignitis.lt/api"
VILNIUS = ZoneInfo("Europe/Vilnius")

MAIN = 100001
GARAGE = 100002


class FakeIgnitis:
    """Answers like the real server (made from the real answers of the test run).

    Every finished hour of every object uses `per_hour[uoid]` kWh. `now` is the real time
    of the server; hours that did not happen yet are listed with zeros and no data type,
    which is how the server lists a day that has just started.
    """

    def __init__(self, aioclient_mock, now_utc: datetime) -> None:
        self.mock = aioclient_mock
        self.now_utc = now_utc
        self.per_hour = {MAIN: 1.0, GARAGE: 0.1}
        self.names = {MAIN: "Main house", GARAGE: "Garage"}
        self.data_lag_hours = 0
        self.token = "tok-1"
        self.logins = 0
        self.usage_requests: list[tuple[int, str]] = []
        self.reject_token_once = False
        self.reject_all = False
        self.rate_limit = False
        self.block_once = False
        self.block_all = False
        self.login_ok = True
        self.login_exc = None
        self.login_rate_limit = False
        aioclient_mock.post(f"{BASE}/users/login", side_effect=self._login)
        aioclient_mock.get(f"{BASE}/users/data", side_effect=self._user)
        aioclient_mock.get(re.compile(rf"{re.escape(BASE)}/v2/objects/usage/"), side_effect=self._usage)

    @staticmethod
    def _response(status=200, payload=None, text=None):
        from pytest_homeassistant_custom_component.test_util.aiohttp import (
            AiohttpClientMockResponse,
        )

        body = text if text is not None else json_dumps(payload)
        return AiohttpClientMockResponse("get", None, status=status, text=body)

    async def _login(self, method, url, data):
        self.logins += 1
        if self.login_exc is not None:
            raise self.login_exc
        if self.login_rate_limit:
            return self._response(429, {"message": "slow down"})
        if not self.login_ok:
            return self._response(401, {"message": "bad"})
        self.token = f"tok-{self.logins}"
        return self._response(200, {"token": self.token, "user": {}, "unread_messages_count": 0})

    async def _user(self, method, url, data):
        if self.reject_all:
            return self._response(200, text="<html>Request Rejected</html>")
        if self.rate_limit:
            return self._response(429, {"message": "slow down"})
        if self.block_all:
            return self._response(403, {"message": "refused"})
        if self.block_once:
            self.block_once = False
            return self._response(403, {"message": "refused"})
        if self.reject_token_once:
            self.reject_token_once = False
            return self._response(401, {"message": "expired"})
        objects = [
            {"id": 1, "uoid": uoid, "name": name, "address": "x", "object": {"name": name}}
            for uoid, name in self.names.items()
        ]
        return self._response(200, {"id": 42, "objects": objects})

    async def _usage(self, method, url, data):
        if self.reject_all:
            return self._response(200, text="<html>Request Rejected</html>")
        if self.rate_limit:
            return self._response(429, {"message": "slow down"})
        if self.block_all:
            return self._response(403, {"message": "refused"})
        uoid = int(str(url.path).split("/")[-2])
        day = date.fromisoformat(url.query["dateFrom"])
        self.usage_requests.append((uoid, day.isoformat()))
        points = []
        for hour in range(24):
            naive = datetime(day.year, day.month, day.day, hour)
            start = naive.replace(tzinfo=VILNIUS)
            done = start.timestamp() + 3600 <= (
                self.now_utc - timedelta(hours=self.data_lag_hours)
            ).timestamp()
            points.append(
                {
                    "consumed": self.per_hour[uoid] if done else 0,
                    "consumed_types": ["EST"] if done else [],
                    "supplied": 0,
                    "supplied_types": [],
                    "group": f"{hour:02d}:00",
                    "startTime": naive.strftime("%Y-%m-%d %H:%M:%S"),
                    "price": 24.39874,
                }
            )
        return self._response(200, {"summary": {}, "data": points})


@pytest.fixture
def now_utc() -> datetime:
    """Friday 27 Nov 2026, 10:00 UTC = 12:00 in Vilnius (winter time)."""
    return datetime(2026, 11, 27, 10, 0, tzinfo=ZoneInfo("UTC"))


@pytest.fixture
def server(aioclient_mock, now_utc) -> FakeIgnitis:
    return FakeIgnitis(aioclient_mock, now_utc)


@pytest.fixture
def entry(hass) -> MockConfigEntry:
    config = MockConfigEntry(
        domain=DOMAIN,
        title="me@example.com",
        unique_id="42",
        data={CONF_EMAIL: "me@example.com", CONF_PASSWORD: "secret"},
    )
    config.add_to_hass(hass)
    return config
