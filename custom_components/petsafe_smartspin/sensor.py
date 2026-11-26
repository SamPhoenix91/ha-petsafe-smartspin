"""Six read-only sensors, with shared availability and device identity."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import UnitOfMass, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import SmartSpinConfigEntry
from .coordinator import SmartSpinCoordinator
from .entity import device_info

DESCRIPTIONS = (
    SensorEntityDescription(key="status", translation_key="status"),
    SensorEntityDescription(key="fault", translation_key="fault"),
    SensorEntityDescription(key="clean_control_state", translation_key="clean_control_state"),
    SensorEntityDescription(key="history_record", translation_key="history_record"),
    SensorEntityDescription(key="visits_today", translation_key="visits_today"),
    SensorEntityDescription(
        key="last_seen",
        translation_key="last_seen",
        device_class=SensorDeviceClass.TIMESTAMP,
    ),
)

# Local, from DP 102 pushed after each visit; restored across restarts.
VISIT_DESCRIPTIONS = (
    SensorEntityDescription(
        key="cat_weight",
        translation_key="cat_weight",
        device_class=SensorDeviceClass.WEIGHT,
        native_unit_of_measurement=UnitOfMass.KILOGRAMS,
        suggested_display_precision=2,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="visit_duration",
        translation_key="visit_duration",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="visit_time", translation_key="visit_time", device_class=SensorDeviceClass.TIMESTAMP
    ),
)

RAW_DESCRIPTION = SensorEntityDescription(
    key="raw_dps",
    translation_key="raw_dps",
    entity_category=EntityCategory.DIAGNOSTIC,
)


CLOUD_DESCRIPTIONS = (
    SensorEntityDescription(
        key="last_visit_weight",
        translation_key="last_visit_weight",
        device_class=SensorDeviceClass.WEIGHT,
        native_unit_of_measurement=UnitOfMass.KILOGRAMS,
        suggested_display_precision=1,
    ),
    SensorEntityDescription(
        key="last_visit_duration",
        translation_key="last_visit_duration",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
    ),
    SensorEntityDescription(
        key="last_visit", translation_key="last_visit", device_class=SensorDeviceClass.TIMESTAMP
    ),
    SensorEntityDescription(
        key="cloud_last_checked",
        translation_key="cloud_last_checked",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SmartSpinConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities(
        SmartSpinSensor(entry.runtime_data, description) for description in DESCRIPTIONS
    )
    async_add_entities([SmartSpinRawSensor(entry.runtime_data, RAW_DESCRIPTION)])
    async_add_entities(
        SmartSpinVisitSensor(entry.runtime_data, description) for description in VISIT_DESCRIPTIONS
    )
    if entry.runtime_data.cloud_coordinator is not None:
        async_add_entities(
            SmartSpinCloudSensor(entry.runtime_data.cloud_coordinator, description)
            for description in CLOUD_DESCRIPTIONS
        )


class SmartSpinSensor(CoordinatorEntity[SmartSpinCoordinator], SensorEntity):
    """Expose raw, proven DP meanings, without interpreting fault bits or events."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: SmartSpinCoordinator, description: SensorEntityDescription
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.device_id}_{description.key}"
        self._attr_device_info = device_info(coordinator.device_id)

    @property
    def native_value(self):
        if not self.coordinator.last_update_success or self.coordinator.data is None:
            return None
        return getattr(self.coordinator.data, self.entity_description.key)


class SmartSpinVisitSensor(SmartSpinSensor, RestoreSensor):
    """Last visit's weight/duration/time; keeps the last value when nothing new arrives."""

    _restored = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_sensor_data()) is not None:
            value = last.native_value
            if self.entity_description.key == "visit_time" and isinstance(value, str):
                try:
                    value = datetime.fromisoformat(value)
                except ValueError:
                    value = None
            self._restored = value

    @property
    def native_value(self):
        data = self.coordinator.data
        value = getattr(data, self.entity_description.key, None) if data else None
        if value is not None:
            self._restored = value
        return self._restored

    @property
    def available(self) -> bool:
        return self._restored is not None or super().available


class SmartSpinRawSensor(SmartSpinSensor):
    """Every data point as compact text, so HA history shows what changes live."""

    @property
    def native_value(self):
        if not self.coordinator.last_update_success or self.coordinator.data is None:
            return None
        dps = self.coordinator.data.raw_dps
        # Motor current (101) changes constantly while cleaning; keep it out of the state.
        text = " ".join(
            f"{k}={dps[k]}" for k in sorted(dps, key=lambda k: (len(k), k)) if k != "101"
        )
        return text[:255]

    @property
    def extra_state_attributes(self):
        if not self.coordinator.last_update_success or self.coordinator.data is None:
            return None
        return {f"dp_{k}": v for k, v in self.coordinator.data.raw_dps.items()}


class SmartSpinCloudSensor(SmartSpinSensor):
    """Last reported visit, not a live scale reading or cat identity."""

    @property
    def native_value(self):
        if not self.coordinator.last_update_success or self.coordinator.data is None:
            return None
        data = self.coordinator.data
        key = self.entity_description.key
        if key == "cloud_last_checked":
            return data.fetched_at
        if not data.visits:
            return None
        visit = data.visits[0]
        return {
            "last_visit_weight": visit.weight_kg,
            "last_visit_duration": visit.duration_seconds,
            "last_visit": visit.timestamp,
        }[key]

    @property
    def extra_state_attributes(self):
        if (
            self.entity_description.key != "last_visit"
            or not self.coordinator.last_update_success
            or self.coordinator.data is None
        ):
            return None
        return {
            "recent_visits": [
                {
                    "time": visit.timestamp.isoformat(),
                    "weight_kg": visit.weight_kg,
                    "duration_seconds": visit.duration_seconds,
                }
                for visit in self.coordinator.data.visits[:10]
            ]
        }
