"""Config flow for the SimpelStrøm integration."""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import CONF_API_KEY, DOMAIN, NAME
from .coordinator import (
    SimpelstromAuthError,
    SimpelstromConnectionError,
    async_fetch_prices,
    normalize_api_key,
)

_LOGGER = logging.getLogger(__name__)

STEP_USER_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_API_KEY): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        )
    }
)


def _build_unique_id(payload: dict[str, Any]) -> str:
    """Build a privacy-preserving unique ID without storing raw meter IDs."""
    maalepunkt = payload.get("maalepunkt")
    if maalepunkt is not None:
        cleaned = str(maalepunkt).strip()
        if cleaned:
            return hashlib.sha256(cleaned.encode("utf-8")).hexdigest()[:16]
    return DOMAIN


class SimpelstromConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for SimpelStrøm."""

    VERSION = 1

    async def _async_validate_api_key(
        self,
        raw_key: str,
    ) -> tuple[dict[str, Any], str]:
        """Validate the API key and return (payload, token_to_store)."""
        api_key = normalize_api_key(raw_key)
        if not api_key:
            raise SimpelstromAuthError("API key is empty")

        session = async_get_clientsession(self.hass)
        payload, renewed_token = await async_fetch_prices(session, api_key)
        return payload, renewed_token or api_key

    async def async_step_user(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Handle the initial configuration step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            try:
                payload, token_to_store = await self._async_validate_api_key(
                    str(user_input[CONF_API_KEY])
                )
            except SimpelstromAuthError:
                errors["base"] = "invalid_auth"
            except SimpelstromConnectionError:
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error during SimpelStrøm setup")
                errors["base"] = "unknown"
            else:
                await self.async_set_unique_id(_build_unique_id(payload))
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=NAME,
                    data={CONF_API_KEY: token_to_store},
                )

        return self.async_show_form(
            step_id="user",
            data_schema=STEP_USER_DATA_SCHEMA,
            errors=errors,
        )

    async def async_step_reauth(
        self,
        entry_data: Mapping[str, Any],
    ) -> ConfigFlowResult:
        """Handle reauthentication when the API key is rejected."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Confirm updated API key during reauthentication."""
        errors: dict[str, str] = {}

        if user_input is not None:
            try:
                _payload, token_to_store = await self._async_validate_api_key(
                    str(user_input[CONF_API_KEY])
                )
            except SimpelstromAuthError:
                errors["base"] = "invalid_auth"
            except SimpelstromConnectionError:
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception(
                    "Unexpected error during SimpelStrøm reauthentication"
                )
                errors["base"] = "unknown"
            else:
                reauth_entry = self._get_reauth_entry()
                return self.async_update_reload_and_abort(
                    reauth_entry,
                    data_updates={CONF_API_KEY: token_to_store},
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=STEP_USER_DATA_SCHEMA,
            errors=errors,
        )
