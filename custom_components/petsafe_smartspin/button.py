"""Buttons: 'Clean now' (sends DP 106 = cleaning) and 'Mark drawer emptied'
(resets the Drawer full sensor inside HA only; nothing is sent to the box)."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SmartSpinConfigEntry
from .api import DP_CLEAN
from .coordinator import SmartSpinCoordinator
from .entity import device_info

EMPTIED = ButtonEntityDescription(
    key="drawer_emptied", translation_key="drawer_emptied", icon="mdi:delete-empty"
)
CLEAN = ButtonEntityDescription(key="clean_now", translation_key="clean_now", icon="mdi:broom")

# Never start a clean in these states; the box would pause anyway, but don't try.
BLOCKED = {
    "cat_get_in": "a cat is in the box",
    "cleaning": "it's already cleaning",
    "Error": "the box is reporting an error (lid off?)",
    "garbage_box_full": "the waste drawer is full",
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SmartSpinConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities(
        [SmartSpinCleanNow(entry.runtime_data), SmartSpinDrawerEmptied(entry.runtime_data)]
    )


class _Base(ButtonEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator: SmartSpinCoordinator, description) -> None:
        self.entity_description = description
        self._coordinator = coordinator
        self._attr_unique_id = f"{coordinator.device_id}_{description.key}"
        self._attr_device_info = device_info(coordinator.device_id)


class SmartSpinDrawerEmptied(_Base):
    def __init__(self, coordinator: SmartSpinCoordinator) -> None:
        super().__init__(coordinator, EMPTIED)

    async def async_press(self) -> None:
        self._coordinator.mark_drawer_emptied()


class SmartSpinCleanNow(_Base):
    def __init__(self, coordinator: SmartSpinCoordinator) -> None:
        super().__init__(coordinator, CLEAN)

    async def async_press(self) -> None:
        data = self._coordinator.data
        if data is None or not self._coordinator.last_update_success:
            raise HomeAssistantError("SmartSpin isn't connected right now")
        if reason := BLOCKED.get(data.status):
            raise HomeAssistantError(f"Not starting a clean: {reason}")
        if data.error_codes:
            raise HomeAssistantError(f"Not starting a clean: error {', '.join(data.error_codes)}")
        self._coordinator.send(DP_CLEAN, "cleaning")
