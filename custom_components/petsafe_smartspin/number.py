"""Clean delay (DP 5): minutes after a visit before the box auto-cleans, 1-60."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberEntityDescription, NumberMode
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import SmartSpinConfigEntry
from .api import DP_CLEAN_DELAY
from .coordinator import SmartSpinCoordinator
from .entity import device_info

DESCRIPTION = NumberEntityDescription(
    key="clean_delay",
    translation_key="clean_delay",
    icon="mdi:timer-sand",
    entity_category=EntityCategory.CONFIG,
    native_min_value=1,
    native_max_value=60,
    native_step=1,
    native_unit_of_measurement=UnitOfTime.MINUTES,
    mode=NumberMode.BOX,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SmartSpinConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities([SmartSpinCleanDelay(entry.runtime_data)])


class SmartSpinCleanDelay(CoordinatorEntity[SmartSpinCoordinator], NumberEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator: SmartSpinCoordinator) -> None:
        super().__init__(coordinator)
        self.entity_description = DESCRIPTION
        self._attr_unique_id = f"{coordinator.device_id}_clean_delay"
        self._attr_device_info = device_info(coordinator.device_id)

    @property
    def native_value(self) -> float | None:
        data = self.coordinator.data
        value = data.raw_dps.get(str(DP_CLEAN_DELAY)) if data else None
        return value if type(value) is int else None

    async def async_set_native_value(self, value: float) -> None:
        self.coordinator.send(DP_CLEAN_DELAY, max(1, min(60, round(value))))
