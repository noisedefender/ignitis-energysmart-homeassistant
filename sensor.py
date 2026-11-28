"""Sensors: yesterday, today, this month (total, day, night), money and the latest hour for every metering object."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.const import EntityCategory, UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import IgnitisConfigEntry, IgnitisCoordinator, ObjectSnapshot

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class IgnitisSensorDescription(SensorEntityDescription):
    """Describes one sensor."""

    value_fn: Callable[[ObjectSnapshot], float | datetime | None]
    attrs_fn: Callable[[ObjectSnapshot], dict[str, Any]] | None = None


SENSORS: tuple[IgnitisSensorDescription, ...] = (
    IgnitisSensorDescription(
        key="consumption_yesterday",
        name="Consumption yesterday",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        value_fn=lambda snapshot: snapshot.yesterday_kwh,
    ),
    IgnitisSensorDescription(
        key="consumption_this_month",
        name="Consumption this month",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        value_fn=lambda snapshot: snapshot.month_kwh,
        attrs_fn=lambda snapshot: {
            "days_counted": snapshot.month_days,
            "through": snapshot.month_through,
        },
    ),
    IgnitisSensorDescription(
        key="day_tariff_yesterday",
        name="Day tariff yesterday",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        value_fn=lambda snapshot: snapshot.yesterday_day_kwh,
    ),
    IgnitisSensorDescription(
        key="night_tariff_yesterday",
        name="Night tariff yesterday",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        value_fn=lambda snapshot: snapshot.yesterday_night_kwh,
    ),
    IgnitisSensorDescription(
        key="day_tariff_this_month",
        name="Day tariff this month",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        value_fn=lambda snapshot: snapshot.month_day_kwh,
    ),
    IgnitisSensorDescription(
        key="night_tariff_this_month",
        name="Night tariff this month",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        value_fn=lambda snapshot: snapshot.month_night_kwh,
    ),
    IgnitisSensorDescription(
        key="cost_yesterday",
        name="Cost yesterday",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement="EUR",
        suggested_display_precision=2,
        value_fn=lambda snapshot: snapshot.yesterday_cost,
    ),
    IgnitisSensorDescription(
        key="cost_this_month",
        name="Cost this month",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement="EUR",
        suggested_display_precision=2,
        value_fn=lambda snapshot: snapshot.month_cost,
    ),
    IgnitisSensorDescription(
        key="consumption_today",
        name="Consumption today",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        value_fn=lambda snapshot: snapshot.today_kwh,
    ),
    IgnitisSensorDescription(
        key="consumption_last_hour",
        name="Consumption last hour",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=3,
        value_fn=lambda snapshot: snapshot.latest_hour_kwh,
        attrs_fn=lambda snapshot: {"hour_start": snapshot.latest_hour_start},
    ),
    IgnitisSensorDescription(
        key="data_until",
        name="Data available until",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda snapshot: snapshot.data_until,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: IgnitisConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the sensors for every metering object."""
    coordinator = entry.runtime_data
    async_add_entities(
        IgnitisSensor(coordinator, uoid, description)
        for uoid in coordinator.data
        for description in SENSORS
    )


class IgnitisSensor(CoordinatorEntity[IgnitisCoordinator], SensorEntity):
    """One value of one metering object."""

    _attr_has_entity_name = True
    entity_description: IgnitisSensorDescription

    def __init__(
        self,
        coordinator: IgnitisCoordinator,
        uoid: int,
        description: IgnitisSensorDescription,
    ) -> None:
        """Set up the sensor."""
        super().__init__(coordinator)
        self.entity_description = description
        self._uoid = uoid
        self._attr_unique_id = f"{uoid}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, str(uoid))},
            name=coordinator.data[uoid].name,
            manufacturer="Ignitis",
            model="EnergySmart metering object",
        )

    @property
    def available(self) -> bool:
        """Unavailable when the server gave nothing for this object."""
        return super().available and self._uoid in self.coordinator.data

    @property
    def native_value(self) -> float | datetime | None:
        """Return the value."""
        return self.entity_description.value_fn(self.coordinator.data[self._uoid])

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return extra attributes, if the sensor has any."""
        if self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(self.coordinator.data[self._uoid])
