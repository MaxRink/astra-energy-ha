"""Astra Energy sensors."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import UnitOfEnergy, UnitOfPower
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import AstraMeterReading
from .const import (
    ATTR_LAST_PROVIDER_UPDATE,
    ATTR_LEGACY_METER_ID,
    ATTR_METER_ID,
    ATTR_RAW_METER_ID,
    ATTR_SOURCE,
    DOMAIN,
    SENSOR_OBJECT_IDS,
)
from .coordinator import AstraEnergyCoordinator


@dataclass(frozen=True, kw_only=True)
class AstraSensorEntityDescription(SensorEntityDescription):
    """Astra sensor description."""

    value_attr: str


@dataclass(frozen=True, kw_only=True)
class AstraCoordinatorSensorEntityDescription(SensorEntityDescription):
    """Coordinator-level Astra diagnostic sensor description."""


COORDINATOR_SENSOR_DESCRIPTIONS: tuple[AstraCoordinatorSensorEntityDescription, ...] = (
    AstraCoordinatorSensorEntityDescription(
        key="api_status",
        translation_key="api_status",
        icon="mdi:api",
        entity_category=EntityCategory.DIAGNOSTIC,
        device_class=SensorDeviceClass.ENUM,
        options=[
            "unknown",
            "ok",
            "error",
            "unavailable",
            "protocol_error",
            "deferred",
            "invalid_auth",
            "browser_proxy",
            "disabled",
            "not_logged_in",
        ],
    ),
    AstraCoordinatorSensorEntityDescription(
        key="last_successful_source",
        translation_key="last_successful_source",
        icon="mdi:import",
        entity_category=EntityCategory.DIAGNOSTIC,
        device_class=SensorDeviceClass.ENUM,
        options=["mobile", "recorder", "api", "web", "browser_proxy", "none", "unknown"],
    ),
    AstraCoordinatorSensorEntityDescription(
        key="web_session_status",
        translation_key="web_session_status",
        icon="mdi:web",
        entity_category=EntityCategory.DIAGNOSTIC,
        device_class=SensorDeviceClass.ENUM,
        options=[
            "ok",
            "error",
            "deferred",
            "invalid_auth",
            "disabled",
            "not_configured",
            "missing_session_id",
            "missing_graph_id",
            "missing_cookie",
            "login_required",
            "unreachable",
            "expired",
            "invalid_response",
            "no_data",
        ],
    ),
    AstraCoordinatorSensorEntityDescription(
        key="browser_proxy_status",
        translation_key="browser_proxy_status",
        icon="mdi:server-network",
        entity_category=EntityCategory.DIAGNOSTIC,
        device_class=SensorDeviceClass.ENUM,
        options=[
            "ok",
            "error",
            "deferred",
            "invalid_auth",
            "disabled",
            "not_configured",
            "unauthorized",
            "not_logged_in",
            "idle",
            "rejected",
        ],
    ),
    AstraCoordinatorSensorEntityDescription(
        key="last_successful_age",
        translation_key="last_successful_age",
        icon="mdi:clock-check-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement="s",
        device_class=SensorDeviceClass.DURATION,
        suggested_display_precision=0,
    ),
    AstraCoordinatorSensorEntityDescription(
        key="response_class",
        translation_key="response_class",
        icon="mdi:message-processing-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
        device_class=SensorDeviceClass.ENUM,
        options=["unknown", "json", "empty_html", "deferred_protocol", "rate_limited", "network_error", "auth_error", "protocol_error", "http_error", "browser_proxy"],
    ),
)

_DEFERRED_UNAVAILABLE_STATE_CLASSES = {
    SensorStateClass.TOTAL,
    SensorStateClass.TOTAL_INCREASING,
}
_SAFE_DEFERRED_READING_SOURCES = {
    "recorder_fallback",
}


SENSOR_DESCRIPTIONS: tuple[AstraSensorEntityDescription, ...] = (
    AstraSensorEntityDescription(
        key="power",
        translation_key="power",
        value_attr="power_w",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=False,
    ),
    AstraSensorEntityDescription(
        key="imported_energy",
        translation_key="imported_energy",
        value_attr="grid_kwh_total",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
    ),
    AstraSensorEntityDescription(
        key="solar_energy",
        translation_key="solar_energy",
        value_attr="solar_kwh_total",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
    ),
    AstraSensorEntityDescription(
        key="total_energy",
        translation_key="total_energy",
        value_attr="total_kwh",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
    ),
    AstraSensorEntityDescription(
        key="unsmoothed_imported_energy",
        translation_key="unsmoothed_imported_energy",
        value_attr="unsmoothed_grid_kwh_total",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
    ),
    AstraSensorEntityDescription(
        key="unsmoothed_solar_energy",
        translation_key="unsmoothed_solar_energy",
        value_attr="unsmoothed_solar_kwh_total",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
    ),
    AstraSensorEntityDescription(
        key="unsmoothed_total_energy",
        translation_key="unsmoothed_total_energy",
        value_attr="unsmoothed_total_kwh",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
    ),
    AstraSensorEntityDescription(
        key="raw_grid_energy",
        translation_key="raw_grid_energy",
        value_attr="raw_grid_kwh_total",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
    ),
    AstraSensorEntityDescription(
        key="grid_price",
        translation_key="grid_price",
        value_attr="grid_price_gross_eur_per_kwh",
        native_unit_of_measurement="EUR/kWh",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=5,
    ),
    AstraSensorEntityDescription(
        key="solar_price",
        translation_key="solar_price",
        value_attr="solar_price_gross_eur_per_kwh",
        native_unit_of_measurement="EUR/kWh",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=5,
    ),
    AstraSensorEntityDescription(
        key="grid_energy_cost_total",
        translation_key="grid_energy_cost_total",
        value_attr="grid_cost_total_gross_eur",
        native_unit_of_measurement="EUR",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
    ),
    AstraSensorEntityDescription(
        key="solar_energy_cost_total",
        translation_key="solar_energy_cost_total",
        value_attr="solar_cost_total_gross_eur",
        native_unit_of_measurement="EUR",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
    ),
    AstraSensorEntityDescription(
        key="total_energy_cost_total",
        translation_key="total_energy_cost_total",
        value_attr="total_cost_total_gross_eur",
        native_unit_of_measurement="EUR",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
    ),
    AstraSensorEntityDescription(
        key="current_month_grid_energy",
        translation_key="current_month_grid_energy",
        value_attr="current_month_grid_kwh",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
    ),
    AstraSensorEntityDescription(
        key="current_month_solar_energy",
        translation_key="current_month_solar_energy",
        value_attr="current_month_solar_kwh",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
    ),
    AstraSensorEntityDescription(
        key="current_month_total_energy",
        translation_key="current_month_total_energy",
        value_attr="current_month_total_kwh",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
    ),
    AstraSensorEntityDescription(
        key="current_month_grid_cost",
        translation_key="current_month_grid_cost",
        value_attr="current_month_grid_cost_gross_eur",
        native_unit_of_measurement="EUR",
        device_class=SensorDeviceClass.MONETARY,
    ),
    AstraSensorEntityDescription(
        key="current_month_solar_cost",
        translation_key="current_month_solar_cost",
        value_attr="current_month_solar_cost_gross_eur",
        native_unit_of_measurement="EUR",
        device_class=SensorDeviceClass.MONETARY,
    ),
    AstraSensorEntityDescription(
        key="current_month_total_cost",
        translation_key="current_month_total_cost",
        value_attr="current_month_total_cost_gross_eur",
        native_unit_of_measurement="EUR",
        device_class=SensorDeviceClass.MONETARY,
    ),
    AstraSensorEntityDescription(
        key="current_year_grid_energy",
        translation_key="current_year_grid_energy",
        value_attr="current_year_grid_kwh",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
    ),
    AstraSensorEntityDescription(
        key="current_year_solar_energy",
        translation_key="current_year_solar_energy",
        value_attr="current_year_solar_kwh",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
    ),
    AstraSensorEntityDescription(
        key="current_year_total_energy",
        translation_key="current_year_total_energy",
        value_attr="current_year_total_kwh",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
    ),
    AstraSensorEntityDescription(
        key="current_year_raw_grid_energy",
        translation_key="current_year_raw_grid_energy",
        value_attr="current_year_raw_grid_kwh",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
    ),
    AstraSensorEntityDescription(
        key="current_year_grid_cost",
        translation_key="current_year_grid_cost",
        value_attr="current_year_grid_cost_gross_eur",
        native_unit_of_measurement="EUR",
        device_class=SensorDeviceClass.MONETARY,
    ),
    AstraSensorEntityDescription(
        key="current_year_solar_cost",
        translation_key="current_year_solar_cost",
        value_attr="current_year_solar_cost_gross_eur",
        native_unit_of_measurement="EUR",
        device_class=SensorDeviceClass.MONETARY,
    ),
    AstraSensorEntityDescription(
        key="current_year_total_cost",
        translation_key="current_year_total_cost",
        value_attr="current_year_total_cost_gross_eur",
        native_unit_of_measurement="EUR",
        device_class=SensorDeviceClass.MONETARY,
    ),
    AstraSensorEntityDescription(
        key="autarky",
        translation_key="autarky",
        icon="mdi:home-battery",
        value_attr="autarky_percent",
        native_unit_of_measurement="%",
        state_class=SensorStateClass.MEASUREMENT,
    ),
    AstraSensorEntityDescription(
        key="pv_co2_savings",
        translation_key="pv_co2_savings",
        icon="mdi:leaf",
        value_attr="pv_co2_savings_t",
        native_unit_of_measurement="t",
        state_class=SensorStateClass.MEASUREMENT,
    ),
    AstraSensorEntityDescription(
        key="tax_rate",
        translation_key="tax_rate",
        value_attr="tax_rate",
        native_unit_of_measurement="%",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
    ),
)


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    """Set up Astra Energy sensors."""
    coordinator: AstraEnergyCoordinator = entry.runtime_data
    known_meter_ids: set[str] = set()
    async_add_entities(
        AstraCoordinatorSensor(coordinator, description)
        for description in COORDINATOR_SENSOR_DESCRIPTIONS
    )

    def _add_new_entities() -> None:
        entities: list[AstraEnergySensor] = []
        for reading in coordinator.data.values():
            if reading.meter_id in known_meter_ids:
                continue
            known_meter_ids.add(reading.meter_id)
            entities.extend(
                AstraEnergySensor(coordinator, reading.meter_id, description)
                for description in SENSOR_DESCRIPTIONS
            )
        if entities:
            async_add_entities(entities)

    _add_new_entities()
    entry.async_on_unload(coordinator.async_add_listener(_add_new_entities))


class AstraEnergySensor(CoordinatorEntity[AstraEnergyCoordinator], SensorEntity):
    """Sensor backed by one Astra meter field."""

    entity_description: AstraSensorEntityDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: AstraEnergyCoordinator,
        meter_id: str,
        description: AstraSensorEntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self._meter_id = meter_id
        self.entity_description = description
        self._attr_unique_id = f"{DOMAIN}_{meter_id}_{description.key}"
        # A single meter keeps the historical object id so existing entity ids
        # and statistic ids stay stable.  A second meter would otherwise share
        # the same suggestion, so it gets a discriminator derived from its id.
        if len(coordinator.data or {}) > 1:
            suffix = meter_id[-6:]
            self._attr_suggested_object_id = f"{SENSOR_OBJECT_IDS[description.key]}_{suffix}"
        else:
            self._attr_suggested_object_id = SENSOR_OBJECT_IDS[description.key]

    @property
    def reading(self) -> AstraMeterReading | None:
        """Return the latest reading for this sensor."""
        return self.coordinator.data.get(self._meter_id)

    @property
    def available(self) -> bool:
        """Return whether the value is currently safe to publish."""
        try:
            coordinator_available = super().available
        except AttributeError:
            coordinator_available = True
        if not coordinator_available or self.reading is None:
            return False
        if (
            self.coordinator.api_status == "deferred"
            and _is_safe_deferred_reading(self.reading)
        ):
            return True
        return not (
            self.coordinator.api_status == "deferred"
            and self.entity_description.state_class in _DEFERRED_UNAVAILABLE_STATE_CLASSES
        )

    @property
    def native_value(self):
        """Return sensor value."""
        reading = self.reading
        if reading is None:
            return None
        value = getattr(reading, self.entity_description.value_attr)
        if self.entity_description.key == "tax_rate" and value is not None:
            return value * 100
        return value

    @property
    def extra_state_attributes(self) -> dict[str, str | None]:
        """Return debug-safe state attributes."""
        reading = self.reading
        if reading is None:
            return {ATTR_METER_ID: self._meter_id, ATTR_SOURCE: DOMAIN}
        attributes = {
            ATTR_METER_ID: reading.meter_id,
            ATTR_RAW_METER_ID: reading.raw_meter_id,
            ATTR_LEGACY_METER_ID: reading.legacy_meter_id,
            ATTR_LAST_PROVIDER_UPDATE: reading.timestamp.isoformat() if reading.timestamp else None,
            ATTR_SOURCE: DOMAIN,
        }
        if self.entity_description.key in {"grid_price", "solar_price", "tax_rate"}:
            attributes.update(
                {
                    "grid_price_net_eur_per_kwh": reading.grid_price_net_eur_per_kwh,
                    "solar_price_net_eur_per_kwh": reading.solar_price_net_eur_per_kwh,
                    "tax_rate": reading.tax_rate,
                    "price_includes_tax": self.entity_description.key != "tax_rate",
                    "price_source": "configured_observed_astra_tariff",
                }
            )
        return attributes

    @property
    def device_info(self):
        """Return device information."""
        reading = self.reading
        serial = reading.raw_meter_id if reading else None
        # Every meter used to share one device name, so the second meter was
        # indistinguishable in the device list. The name comes from the meter id
        # only: the provider serial is absent on recorder fallback readings, so
        # using it would rename the device whenever the source changes.
        return {
            "identifiers": {(DOMAIN, self._meter_id)},
            "manufacturer": "Astra",
            "model": "Energy meter",
            "name": f"Astra Energy Meter {self._meter_id[-6:]}",
            "serial_number": serial or self._meter_id,
        }


def _is_safe_deferred_reading(reading: AstraMeterReading) -> bool:
    """Return whether a deferred reading is a known-good local fallback."""
    raw = reading.raw or {}
    return raw.get("source") in _SAFE_DEFERRED_READING_SOURCES


class AstraCoordinatorSensor(CoordinatorEntity[AstraEnergyCoordinator], SensorEntity):
    """Sensor backed by coordinator status rather than one meter field."""

    entity_description: AstraCoordinatorSensorEntityDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: AstraEnergyCoordinator,
        description: AstraCoordinatorSensorEntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        entry_id = coordinator.config_entry.entry_id
        self._attr_unique_id = f"{DOMAIN}_{entry_id}_{description.key}"
        self._attr_suggested_object_id = SENSOR_OBJECT_IDS[description.key]

    @property
    def native_value(self):
        """Return coordinator status."""
        if self.entity_description.key == "api_status":
            # Home Assistant reserves ``unknown`` and ``unavailable`` as
            # state-machine values. Returning them as a sensor state raises
            # during entity setup; ``None`` correctly keeps the diagnostic
            # sensor unavailable until the first coordinator result.
            status = self.coordinator.api_status
            return None if status in {None, "unknown", "unavailable"} else status
        if self.entity_description.key == "last_successful_source":
            return self.coordinator.last_successful_source
        if self.entity_description.key == "web_session_status":
            return self.coordinator.web_session_status.get("status")
        if self.entity_description.key == "browser_proxy_status":
            return self.coordinator.browser_proxy_status.get("status")
        if self.entity_description.key == "last_successful_age":
            if self.coordinator.last_successful_at is None:
                return None
            from homeassistant.util import dt as dt_util
            return max(0, (dt_util.utcnow() - self.coordinator.last_successful_at).total_seconds())
        if self.entity_description.key == "response_class":
            return self.coordinator.response_class
        return None

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        """Return debug-safe coordinator status attributes."""
        attributes: dict[str, object] = {ATTR_SOURCE: DOMAIN}
        if self.entity_description.key == "api_status":
            attributes["last_error"] = self.coordinator.last_error
            attributes["last_update_success"] = self.coordinator.last_update_success
        if self.entity_description.key == "web_session_status":
            attributes.update(self.coordinator.web_session_status)
        if self.entity_description.key == "browser_proxy_status":
            attributes.update(self.coordinator.browser_proxy_status)
        if self.entity_description.key == "last_successful_age":
            attributes["last_successful_at"] = self.coordinator.last_successful_at.isoformat() if self.coordinator.last_successful_at else None
            attributes["deferred_backoff_until"] = self.coordinator._deferred_backoff_until.isoformat() if self.coordinator._deferred_backoff_until else None
        if self.entity_description.key == "response_class":
            attributes["deferred_failures"] = self.coordinator._deferred_failures
        return attributes

    @property
    def device_info(self):
        """Return integration device information."""
        return {
            "identifiers": {(DOMAIN, self.coordinator.config_entry.entry_id)},
            "manufacturer": "Astra",
            "model": "Energy integration",
            "name": "Astra Energy",
        }
