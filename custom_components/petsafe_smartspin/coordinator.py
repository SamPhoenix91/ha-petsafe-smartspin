"""Push-based coordinator: one persistent local connection shared by all entities."""

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import LocalListener, Snapshot, StatusReadError, poll_status
from .const import CONF_DEVICE_ID, CONF_LOCAL_KEY, DOMAIN

_LOGGER = logging.getLogger(__name__)


class SmartSpinCoordinator(DataUpdateCoordinator[Snapshot]):
    """First read is a one-shot poll; afterwards the listener pushes updates."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=None)
        self.device_id = entry.data[CONF_DEVICE_ID]
        self.cloud_coordinator = None
        self._host = entry.data[CONF_HOST]
        self._local_key = entry.data[CONF_LOCAL_KEY]
        self._listener: LocalListener | None = None
        self.emptied_count = 0

    async def _async_update_data(self) -> Snapshot:
        try:
            return await self.hass.async_add_executor_job(
                poll_status, self.device_id, self._host, self._local_key
            )
        except Exception:
            raise UpdateFailed("SmartSpin local status read failed") from None

    def start_listener(self) -> None:
        loop = self.hass.loop
        self._listener = LocalListener(
            self.device_id,
            self._host,
            self._local_key,
            on_update=lambda snap: loop.call_soon_threadsafe(self.async_set_updated_data, snap),
            on_lost=lambda: loop.call_soon_threadsafe(self._lost),
            initial=self.data,
        )
        self._listener.start()

    async def async_stop_listener(self) -> None:
        if self._listener is not None:
            listener, self._listener = self._listener, None
            listener.stop()
            await self.hass.async_add_executor_job(listener.join, 10)

    @callback
    def _lost(self) -> None:
        if self.last_update_success:
            _LOGGER.debug("SmartSpin local connection lost; reconnecting")
            self.last_update_success = False
            self.async_update_listeners()

    def send(self, dp: int, value) -> None:
        """Write one data point over the live connection; the box confirms by push."""
        if self._listener is None:
            raise HomeAssistantError("SmartSpin isn't connected")
        try:
            self._listener.send(dp, value)
        except StatusReadError:
            raise HomeAssistantError(
                "SmartSpin isn't connected right now; try again in a few seconds"
            ) from None

    def mark_drawer_emptied(self) -> None:
        """Local HA-side reset only; nothing is sent to the box."""
        self.emptied_count += 1
        self.async_update_listeners()
