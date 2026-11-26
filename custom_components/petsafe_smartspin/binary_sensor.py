"""Live binary sensors from the box's pushed data points.

Drawer full turns ON when the box flags it live (DP 21 bit 0 / status
`garbage_box_full`) or logs a new `garbage_full` event (DP 107), and turns OFF
when the live flag clears (the box saw it emptied), when a new non-full event is
logged, or when "Mark drawer emptied" is pressed. It survives restarts.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import SmartSpinConfigEntry
from .api import Snapshot
from .coordinator import SmartSpinCoordinator
from .entity import device_info

FULL_EVENT = "garbage_full"


@dataclass(frozen=True, kw_only=True)
class SmartSpinBinaryDescription(BinarySensorEntityDescription):
    is_on_fn: Callable[[Snapshot], bool | None]


SIMPLE = (
    SmartSpinBinaryDescription(
        key="cat_present",
        translation_key="cat_present",
        device_class=BinarySensorDeviceClass.OCCUPANCY,
        icon="mdi:cat",
        is_on_fn=lambda s: s.status == "cat_get_in",
    ),
    SmartSpinBinaryDescription(
        key="cleaning",
        translation_key="cleaning",
        device_class=BinarySensorDeviceClass.RUNNING,
        icon="mdi:rotate-right",
        is_on_fn=lambda s: s.status == "cleaning",
    ),
    SmartSpinBinaryDescription(
        key="error",
        translation_key="error",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=lambda s: bool(s.error_codes),
    ),
    SmartSpinBinaryDescription(
        key="lid_removed",
        translation_key="lid_removed",
        device_class=BinarySensorDeviceClass.PROBLEM,
        icon="mdi:archive-off-outline",
        is_on_fn=lambda s: "E2" in s.error_codes,
    ),
)

DRAWER = BinarySensorEntityDescription(
    key="drawer_full",
    translation_key="drawer_full",
    device_class=BinarySensorDeviceClass.PROBLEM,
    icon="mdi:delete-alert",
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SmartSpinConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities([SmartSpinDrawerFull(coordinator)])
    async_add_entities(SmartSpinBinary(coordinator, d) for d in SIMPLE)


def _device_info(coordinator: SmartSpinCoordinator) -> DeviceInfo:
    return device_info(coordinator.device_id)


class SmartSpinBinary(CoordinatorEntity[SmartSpinCoordinator], BinarySensorEntity):
    _attr_has_entity_name = True
    entity_description: SmartSpinBinaryDescription

    def __init__(self, coordinator: SmartSpinCoordinator, description) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.device_id}_{description.key}"
        self._attr_device_info = _device_info(coordinator)

    @property
    def is_on(self) -> bool | None:
        if self.coordinator.data is None:
            return None
        return self.entity_description.is_on_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self):
        if self.entity_description.key == "error" and self.coordinator.data is not None:
            return {"codes": self.coordinator.data.error_codes}
        return None


class SmartSpinDrawerFull(
    CoordinatorEntity[SmartSpinCoordinator], RestoreEntity, BinarySensorEntity
):
    _attr_has_entity_name = True

    def __init__(self, coordinator: SmartSpinCoordinator) -> None:
        super().__init__(coordinator)
        self.entity_description = DRAWER
        self._attr_unique_id = f"{coordinator.device_id}_drawer_full"
        self._attr_device_info = _device_info(coordinator)
        self._attr_is_on: bool | None = None
        self._last_history: str | None = None
        self._last_live = False
        self._seen_emptied = coordinator.emptied_count

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is not None:
            if last.state in ("on", "off"):
                self._attr_is_on = last.state == "on"
            self._last_history = last.attributes.get("history_record")
        self._apply()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._apply()
        self.async_write_ha_state()

    def _apply(self) -> None:
        if self.coordinator.emptied_count != self._seen_emptied:
            self._seen_emptied = self.coordinator.emptied_count
            self._attr_is_on = False
            return
        data = self.coordinator.data
        if not self.coordinator.last_update_success or data is None:
            return
        live = data.drawer_full_live
        history = data.history_record
        if live:
            self._attr_is_on = True
        elif self._last_live:
            self._attr_is_on = False  # box cleared its own full flag: emptied
        elif history != self._last_history and self._last_history is not None:
            self._attr_is_on = history == FULL_EVENT
        elif self._attr_is_on is None:
            self._attr_is_on = False  # fresh install: only trust live/new events
        self._last_live = live
        self._last_history = history

    @property
    def extra_state_attributes(self):
        return {"history_record": self._last_history}
