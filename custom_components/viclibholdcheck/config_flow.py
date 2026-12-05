"""Config flow for Victorian Libraries Hold Check."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any
import uuid

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import ApiError, AuthError, async_authenticate, async_get_holds
from .const import (
    APP_ID,
    CONF_APP_ID,
    CONF_CARD_NUMBER,
    CONF_DEVICE_ID,
    CONF_INCLUDE_LINKED,
    CONF_LOCALE,
    CONF_PIN,
    CONF_SCAN_INTERVAL,
    DEFAULT_LOCALE,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)

_SECRET = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))

USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_CARD_NUMBER): str,
        vol.Required(CONF_PIN): _SECRET,
        vol.Required(CONF_LOCALE, default=DEFAULT_LOCALE): str,
    }
)

REAUTH_SCHEMA = vol.Schema({vol.Required(CONF_PIN): _SECRET})


class LibraryHoldsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> LibraryHoldsOptionsFlow:
        return LibraryHoldsOptionsFlow()

    async def _login(
        self, data: Mapping[str, Any]
    ) -> tuple[dict[str, Any] | None, str | None]:
        """Log in and prove the new session works. Returns (updates, error)."""
        http = async_get_clientsession(self.hass)
        step = "login"
        try:
            updates = await async_authenticate(http, data)
            step = "holds request"
            await async_get_holds(http, {**data, **updates})
        except AuthError as err:
            _LOGGER.warning("Library %s rejected: %s", step, err)
            return None, "invalid_auth"
        except ApiError as err:
            _LOGGER.warning("Library %s failed: %s", step, err)
            return None, "cannot_connect"
        return updates, None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {
                **user_input,
                CONF_CARD_NUMBER: user_input[CONF_CARD_NUMBER].strip(),
                CONF_APP_ID: APP_ID,
                CONF_DEVICE_ID: str(uuid.uuid4()).upper(),
            }
            await self.async_set_unique_id(data[CONF_CARD_NUMBER])
            self._abort_if_unique_id_configured()
            updates, error = await self._login(data)
            if error:
                errors["base"] = error
            else:
                return self.async_create_entry(
                    title="Victorian Libraries holds", data={**data, **updates}
                )
        suggested = (
            {k: v for k, v in user_input.items() if k != CONF_PIN}
            if user_input
            else None
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, suggested),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            updates, error = await self._login({**entry.data, **user_input})
            if error or updates is None:
                errors["base"] = error or "cannot_connect"
            else:
                return self.async_update_reload_and_abort(
                    entry, data_updates={**user_input, **updates}
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=REAUTH_SCHEMA,
            errors=errors,
        )


class LibraryHoldsOptionsFlow(OptionsFlowWithReload):
    """Options: polling interval and linked accounts."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                data={
                    CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
                    CONF_INCLUDE_LINKED: bool(user_input[CONF_INCLUDE_LINKED]),
                }
            )
        options = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_SCAN_INTERVAL,
                    default=options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_SCAN_INTERVAL,
                        max=MAX_SCAN_INTERVAL,
                        step=5,
                        mode=NumberSelectorMode.BOX,
                        unit_of_measurement="min",
                    )
                ),
                vol.Required(
                    CONF_INCLUDE_LINKED,
                    default=options.get(CONF_INCLUDE_LINKED, False),
                ): BooleanSelector(),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
