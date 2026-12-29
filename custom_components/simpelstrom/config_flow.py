"""Config flow for the SimpelStrøm integration."""

from __future__ import annotations

import hashlib
import logging
import math
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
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

from .const import (
    CONF_API_KEY,
    CONF_HIGH_PRICE_THRESHOLD,
    CONF_LOW_PRICE_THRESHOLD,
    CURRENCY_UNIT,
    DEFAULT_HIGH_PRICE_THRESHOLD,
    DEFAULT_LOW_PRICE_THRESHOLD,
    DOMAIN,
    NAME,
)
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

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: ConfigEntry,
    ) -> SimpelstromOptionsFlow:
        """Return the options flow handler for SimpelStrøm."""
        return SimpelstromOptionsFlow()


def _parse_threshold(value: Any) -> float | None:
    """Safely parse a threshold input into a finite float."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _build_options_schema(low_default: Any, high_default: Any) -> vol.Schema:
    """Build the OptionsFlow schema with numeric box selectors."""
    selector = NumberSelector(
        NumberSelectorConfig(
            min=0.0,
            max=20.0,
            step=0.05,
            mode=NumberSelectorMode.BOX,
            unit_of_measurement=CURRENCY_UNIT,
        )
    )
    return vol.Schema(
        {
            vol.Required(CONF_LOW_PRICE_THRESHOLD, default=low_default): selector,
            vol.Required(CONF_HIGH_PRICE_THRESHOLD, default=high_default): selector,
        }
    )


class SimpelstromOptionsFlow(OptionsFlow):
    """Handle SimpelStrøm price threshold options without reloading or polling."""

    async def async_step_init(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Manage low and high price threshold options."""
        errors: dict[str, str] = {}
        low_default: Any = self.config_entry.options.get(
            CONF_LOW_PRICE_THRESHOLD, DEFAULT_LOW_PRICE_THRESHOLD
        )
        high_default: Any = self.config_entry.options.get(
            CONF_HIGH_PRICE_THRESHOLD, DEFAULT_HIGH_PRICE_THRESHOLD
        )

        if user_input is not None:
            low_input = user_input.get(CONF_LOW_PRICE_THRESHOLD)
            high_input = user_input.get(CONF_HIGH_PRICE_THRESHOLD)
            low_default = low_input
            high_default = high_input

            raw_low = _parse_threshold(low_input)
            raw_high = _parse_threshold(high_input)
            if raw_low is None or raw_high is None:
                errors["base"] = "invalid_thresholds"
            else:
                low = round(raw_low, 2)
                high = round(raw_high, 2)
                if raw_low >= raw_high or low >= high:
                    errors["base"] = "invalid_thresholds"
                else:
                    return self.async_create_entry(
                        title="",
                        data={
                            CONF_LOW_PRICE_THRESHOLD: low,
                            CONF_HIGH_PRICE_THRESHOLD: high,
                        },
                    )

        return self.async_show_form(
            step_id="init",
            data_schema=_build_options_schema(low_default, high_default),
            errors=errors,
        )
