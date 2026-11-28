"""Config flow: asks for the e-mail and password of the EnergySmart account."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import IgnitisApi, IgnitisApiError, IgnitisAuthError, IgnitisConnectionError
from .const import (
    CONF_DAY_PRICE,
    CONF_EXTRA_NIGHT_DATES,
    CONF_HOLIDAYS_NIGHT,
    CONF_NIGHT_PRICE,
    DOMAIN,
    LOGGER,
)
from .tariff import parse_extra_dates

USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_EMAIL): TextSelector(
            TextSelectorConfig(type=TextSelectorType.EMAIL, autocomplete="username")
        ),
        vol.Required(CONF_PASSWORD): TextSelector(
            TextSelectorConfig(
                type=TextSelectorType.PASSWORD, autocomplete="current-password"
            )
        ),
    }
)
REAUTH_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_PASSWORD): TextSelector(
            TextSelectorConfig(
                type=TextSelectorType.PASSWORD, autocomplete="current-password"
            )
        ),
    }
)


PRICE_SELECTOR = NumberSelector(
    NumberSelectorConfig(
        min=0,
        max=10,
        step="any",
        mode=NumberSelectorMode.BOX,
        unit_of_measurement="EUR/kWh",
    )
)


class IgnitisOptionsFlow(OptionsFlowWithReload):
    """Settings of the day/night split and of the prices (Configure button)."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask how holidays and extra days are billed, and the price of a kWh."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                parse_extra_dates(user_input.get(CONF_EXTRA_NIGHT_DATES) or "")
            except ValueError:
                errors[CONF_EXTRA_NIGHT_DATES] = "invalid_dates"
            else:
                return self.async_create_entry(data=user_input)
        schema = vol.Schema(
            {
                vol.Required(CONF_HOLIDAYS_NIGHT, default=True): bool,
                vol.Optional(CONF_EXTRA_NIGHT_DATES, default=""): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.TEXT)
                ),
                vol.Optional(CONF_DAY_PRICE): PRICE_SELECTOR,
                vol.Optional(CONF_NIGHT_PRICE): PRICE_SELECTOR,
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                schema, user_input or self.config_entry.options
            ),
            errors=errors,
        )


class IgnitisConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add an Ignitis EnergySmart account."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> IgnitisOptionsFlow:
        """Return the options flow (the Configure button)."""
        return IgnitisOptionsFlow()

    async def _async_check(self, email: str, password: str) -> str:
        """Try to sign in. Returns an id that stays the same for this account."""
        api = IgnitisApi(async_get_clientsession(self.hass), email, password)
        await api.async_login()
        user = await api.async_get_user()
        account_id = user.get("id") if isinstance(user, dict) else None
        return str(account_id) if account_id is not None else email.lower()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """First step: ask for e-mail and password."""
        errors: dict[str, str] = {}
        if user_input is not None:
            email = user_input[CONF_EMAIL].strip()
            try:
                account_id = await self._async_check(email, user_input[CONF_PASSWORD])
            except IgnitisAuthError:
                errors["base"] = "invalid_auth"
            except (IgnitisConnectionError, IgnitisApiError):
                errors["base"] = "cannot_connect"
            except Exception:  # noqa: BLE001
                LOGGER.exception("Unexpected error while checking the login")
                errors["base"] = "unknown"
            else:
                await self.async_set_unique_id(account_id)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=email,
                    data={CONF_EMAIL: email, CONF_PASSWORD: user_input[CONF_PASSWORD]},
                )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                USER_SCHEMA, {CONF_EMAIL: (user_input or {}).get(CONF_EMAIL)}
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """The saved password stopped working."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the new password."""
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            try:
                await self._async_check(entry.data[CONF_EMAIL], user_input[CONF_PASSWORD])
            except IgnitisAuthError:
                errors["base"] = "invalid_auth"
            except (IgnitisConnectionError, IgnitisApiError):
                errors["base"] = "cannot_connect"
            except Exception:  # noqa: BLE001
                LOGGER.exception("Unexpected error while checking the login")
                errors["base"] = "unknown"
            else:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_PASSWORD: user_input[CONF_PASSWORD]}
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=REAUTH_SCHEMA,
            description_placeholders={"email": entry.data[CONF_EMAIL]},
            errors=errors,
        )
