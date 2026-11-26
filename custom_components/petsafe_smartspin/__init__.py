"""Experimental PetSafe SmartSpin integration (local, protocol 3.4)."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv

from .const import CONF_CLOUD_HISTORY, DOMAIN
from .coordinator import SmartSpinCoordinator

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.BUTTON, Platform.SWITCH, Platform.NUMBER]
type SmartSpinConfigEntry = ConfigEntry[SmartSpinCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: SmartSpinConfigEntry) -> bool:
    """Validate the first status and forward the six sensors."""
    coordinator = SmartSpinCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    if CONF_CLOUD_HISTORY in entry.data:
        from .cloud_coordinator import CloudHistoryCoordinator

        coordinator.cloud_coordinator = CloudHistoryCoordinator(hass, entry)
        # Cloud unavailability must not prevent the local integration starting.
        await coordinator.cloud_coordinator.async_refresh()
    entry.async_on_unload(entry.add_update_listener(async_reload_entry))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Live updates: keep one persistent local connection and listen for pushes.
    coordinator.start_listener()
    entry.async_on_unload(coordinator.async_stop_listener)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SmartSpinConfigEntry) -> bool:
    """Unloading entities removes coordinator listeners and polling."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_reload_entry(hass: HomeAssistant, entry: SmartSpinConfigEntry) -> None:
    """Apply options and verified credential changes with a scoped reload."""
    await hass.config_entries.async_reload(entry.entry_id)
