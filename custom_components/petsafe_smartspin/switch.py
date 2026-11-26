"""Child lock, auto clean and display switches. State always comes from the box's own
push, so a command that the box ignores won't show as applied."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import SmartSpinConfigEntry
from .api import DP_AMBIENT_LIGHT, DP_AUTO_CLEAN, DP_CHILD_LOCK, DP_INDICATOR
from .coordinator import SmartSpinCoordinator
from .entity import device_info


@dataclass(frozen=True, kw_only=True)
class SmartSpinSwitchDescription(SwitchEntityDescription):
    dp: int
    fallback_dp: int | None = None


SWITCHES = (
    SmartSpinSwitchDescription(
        key="child_lock",
        translation_key="child_lock",
        icon="mdi:lock",
        entity_category=EntityCategory.CONFIG,
        dp=DP_CHILD_LOCK,
    ),
    SmartSpinSwitchDescription(
        key="auto_clean",
        translation_key="auto_clean",
        icon="mdi:autorenew",
        entity_category=EntityCategory.CONFIG,
        dp=DP_AUTO_CLEAN,
    ),
    # DP 16 (ambient light) and DP 109 (indicator) both switch the display on
    # this box; write 109, read 109 falling back to 16.
    SmartSpinSwitchDescription(
        key="display",
        translation_key="display",
        icon="mdi:monitor",
        entity_category=EntityCategory.CONFIG,
        dp=DP_INDICATOR,
        fallback_dp=DP_AMBIENT_LIGHT,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SmartSpinConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities(SmartSpinSwitch(entry.runtime_data, d) for d in SWITCHES)


class SmartSpinSwitch(CoordinatorEntity[SmartSpinCoordinator], SwitchEntity):
    _attr_has_entity_name = True
    entity_description: SmartSpinSwitchDescription

    def __init__(self, coordinator: SmartSpinCoordinator, description) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.device_id}_{description.key}_switch"
        self._attr_device_info = device_info(coordinator.device_id)

    @property
    def is_on(self) -> bool | None:
        data = self.coordinator.data
        if data is None:
            return None
        for dp in (self.entity_description.dp, self.entity_description.fallback_dp):
            value = data.raw_dps.get(str(dp)) if dp is not None else None
            if isinstance(value, bool):
                return value
        return None

    @property
    def assumed_state(self) -> bool:
        # Auto clean isn't in the box's status read until it changes; show both buttons.
        return self.is_on is None

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.coordinator.send(self.entity_description.dp, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.coordinator.send(self.entity_description.dp, False)
