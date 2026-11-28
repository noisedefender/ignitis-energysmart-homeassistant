"""Small read-only client for the Ignitis EnergySmart server."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, tzinfo
import json
from typing import Any

import aiohttp

from .const import API_BASE_URL, USER_AGENT

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=30)


class IgnitisError(Exception):
    """Base error of this integration."""

    def __init__(self, message: str, status: int | None = None) -> None:
        """Remember the answer code, so a caller can tell the cases apart."""
        super().__init__(message)
        self.status = status


class IgnitisAuthError(IgnitisError):
    """Wrong password or the saved login stopped working."""


class IgnitisConnectionError(IgnitisError):
    """The server is not reachable, is having a temporary problem, or asked us to wait."""


class IgnitisApiError(IgnitisError):
    """The server answered, but not with something we understand."""


@dataclass(frozen=True, slots=True)
class MeteringObject:
    """One metering point (object) of the account."""

    uoid: int
    name: str


@dataclass(frozen=True, slots=True)
class HourlyReading:
    """Energy of one full hour."""

    start: datetime  # timezone-aware, UTC
    consumed: float  # kWh taken from the grid
    supplied: float  # kWh given to the grid


def _number(value: Any) -> float | None:
    """Return a float, or None when the value is not a number."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.replace(",", "."))
        except ValueError:
            return None
    return None


def parse_objects(user: Any) -> list[MeteringObject]:
    """Read the list of metering objects from the 'users/data' answer."""
    items = user.get("objects") if isinstance(user, dict) else None
    result: list[MeteringObject] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        raw_id = item.get("uoid") if item.get("uoid") is not None else item.get("id")
        try:
            uoid = int(raw_id)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
        inner = item.get("object") if isinstance(item.get("object"), dict) else {}
        name = (
            item.get("name")
            or inner.get("name")
            or item.get("address")
            or inner.get("address")
            or f"Object {uoid}"
        )
        result.append(MeteringObject(uoid=uoid, name=str(name)))
    return result


def parse_hourly(payload: Any, tz: tzinfo) -> list[HourlyReading]:
    """Turn the 'usage' answer for one day into hourly readings (oldest first).

    Hours without data are skipped: the server may list them with zeros.
    """
    items = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        return []
    readings: dict[datetime, HourlyReading] = {}
    previous: datetime | None = None
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            naive = datetime.strptime(str(item.get("startTime")), "%Y-%m-%d %H:%M:%S")  # noqa: DTZ007
        except ValueError:
            continue
        # When clocks go back, one local hour is listed twice in a row.
        fold = 1 if previous == naive else 0
        previous = naive
        consumed = _number(item.get("consumed"))
        if consumed is None:
            continue
        supplied = _number(item.get("supplied")) or 0.0
        has_data = (
            bool(item.get("consumed_types"))
            or bool(item.get("supplied_types"))
            or consumed > 0
            or supplied > 0
        )
        if not has_data:
            continue
        start = naive.replace(tzinfo=tz, fold=fold).astimezone(UTC)
        readings[start] = HourlyReading(start=start, consumed=consumed, supplied=supplied)
    return sorted(readings.values(), key=lambda reading: reading.start)


class IgnitisApi:
    """Talks to energy-smart-api.ignitis.lt the same way the mobile app does."""

    def __init__(self, session: aiohttp.ClientSession, email: str, password: str) -> None:
        """Remember the login data. Nothing is sent yet."""
        self._session = session
        self._email = email
        self._password = password
        self._token: str | None = None

    async def async_login(self) -> None:
        """Sign in and keep the token (the app sends it as X-API-Key)."""
        data = await self._request(
            "POST",
            "users/login",
            form={"email": self._email, "password": self._password},
            login=True,
        )
        token = data.get("token") if isinstance(data, dict) else None
        if not isinstance(token, str) or not token:
            raise IgnitisAuthError("The server did not return a token")
        self._token = token

    async def async_get_user(self) -> Any:
        """Return the profile with the list of metering objects."""
        return await self._async_get("users/data")

    async def async_get_day(self, uoid: int, day: date) -> Any:
        """Return the hourly usage of one object for one local day."""
        return await self._async_get(
            f"v2/objects/usage/{uoid}/day",
            params={
                "dateFrom": day.isoformat(),
                "dateTo": day.isoformat(),
                "interval": "hour",
            },
        )

    async def _async_get(self, path: str, params: dict[str, str] | None = None) -> Any:
        """GET with the saved token; sign in again once if the key was refused."""
        if self._token is None:
            await self.async_login()
        try:
            return await self._request("GET", path, params=params)
        except IgnitisError as err:
            # A refused key (401/403) is worth one new sign-in; anything else
            # (network, 5xx, rate limit, a bad answer) is not.
            if err.status not in (401, 403):
                raise
            await self.async_login()
            return await self._request("GET", path, params=params, just_signed_in=True)

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        form: dict[str, str] | None = None,
        login: bool = False,
        just_signed_in: bool = False,
    ) -> Any:
        url = f"{API_BASE_URL}/{path}"
        headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
        if self._token and not login:
            headers["X-API-Key"] = self._token
        try:
            async with self._session.request(
                method,
                url,
                params=params,
                data=form,
                headers=headers,
                timeout=REQUEST_TIMEOUT,
            ) as response:
                status = response.status
                text = await response.text()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise IgnitisConnectionError(f"Cannot reach the server: {err}") from err

        if "Request Rejected" in text[:2000]:
            raise IgnitisApiError("The server rejected the request (security filter)")
        if status == 429:
            # Rate limit: a temporary problem, not a wrong password.
            raise IgnitisConnectionError("The server asked us to wait (HTTP 429)", 429)
        if status == 403:
            # The firewall or a temporary refusal is normal; a refusal right after a
            # new sign-in means this key really is not accepted.
            if just_signed_in:
                raise IgnitisAuthError("Login refused (HTTP 403)", 403)
            raise IgnitisConnectionError("The server refused the request (HTTP 403)", 403)
        if status >= 500:
            raise IgnitisConnectionError(f"Server error {status}", status)
        if status == 401 or (login and 400 <= status < 500):
            raise IgnitisAuthError(f"Login refused (HTTP {status})", status)
        if status >= 400:
            raise IgnitisApiError(f"HTTP {status}", status)
        try:
            return json.loads(text)
        except ValueError as err:
            raise IgnitisApiError("The server answer is not JSON") from err
