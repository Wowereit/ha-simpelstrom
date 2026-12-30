"""The SimpelStrøm integration."""

from __future__ import annotations

from datetime import datetime
from typing import Final, TypeAlias

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_change

from .coordinator import SimpelstromDataUpdateCoordinator

SimpelstromConfigEntry: TypeAlias = ConfigEntry[SimpelstromDataUpdateCoordinator]

PLATFORMS: Final[list[Platform]] = [Platform.SENSOR]


async def _async_options_updated(
    hass: HomeAssistant,
    entry: SimpelstromConfigEntry,
) -> None:
    """Notify entity listeners when options change without polling the API."""
    coordinator = entry.runtime_data
    new_options = dict(entry.options)
    if new_options == coordinator.last_options:
        return
    coordinator.last_options = new_options
    coordinator.async_update_listeners()


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SimpelstromConfigEntry,
) -> bool:
    """Set up SimpelStrøm from a config entry."""
    coordinator = SimpelstromDataUpdateCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    @callback
    def _async_handle_hour_change(_now: datetime) -> None:
        coordinator.async_update_listeners()

    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    entry.async_on_unload(
        async_track_time_change(
            hass,
            _async_handle_hour_change,
            minute=0,
            second=1,
        )
    )
    return True


async def async_unload_entry(
    hass: HomeAssistant,
    entry: SimpelstromConfigEntry,
) -> bool:
    """Unload a SimpelStrøm config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
