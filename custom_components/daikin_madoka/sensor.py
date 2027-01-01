"""Support for Daikin Madoka sensors."""

from dataclasses import dataclass
from datetime import datetime
from typing import Final

from pymadoka.connection import ConnectionStatus

from homeassistant.components import bluetooth
from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import (
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfEnergy,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import (
    CONF_DEVICE_TYPE,
    CONF_ENABLE_ENERGY,
    CONF_PREFERRED_SOURCE,
    DEFAULT_DEVICE_TYPE,
    DEVICE_TYPE_VENTILATION,
    DOMAIN,
    ENERGY_PARAMETERS,
    ON_DEMAND,
    PERSISTENT,
    THERMISTOR_SENSORS,
)
from .coordinator import MadokaConfigEntry, MadokaCoordinator
from .entity import MadokaEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MadokaConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Daikin sensors based on config_entry."""
    entities: list[MadokaEntity] = []
    # A VAM is an indoor-only unit: it has no outdoor probe and answers
    # argument 0x41 with nothing usable, so the sensor would sit at unknown
    # forever.
    is_ventilation = (
        entry.data.get(CONF_DEVICE_TYPE, DEFAULT_DEVICE_TYPE) == DEVICE_TYPE_VENTILATION
    )
    # The energy counters are opt-in, and so are their sensors. They used to be
    # created regardless, which left six entities per thermostat at "unknown"
    # for good on every install that never turned the option on, and on every
    # unit that keeps no counters at all.
    energy_enabled = entry.options.get(CONF_ENABLE_ENERGY, False)
    for coordinator in entry.runtime_data.values():
        entities.append(MadokaIndoorSensor(coordinator))
        if not is_ventilation:
            entities.append(MadokaOutdoorSensor(coordinator))
            # Not asked of a VAM by pymadoka either (see binary_sensor.py).
            entities.append(MadokaErrorCodeSensor(coordinator))
            # The "Unit status" thermistors of the indoor and outdoor units
            # (#162); a VAM has neither.
            entities.extend(
                MadokaThermistorSensor(coordinator, key) for key in THERMISTOR_SENSORS
            )
        entities.append(MadokaRssiSensor(coordinator))
        entities.append(MadokaLastUpdateSensor(coordinator))
        entities.append(MadokaManualChangeSensor(coordinator))
        entities.append(MadokaManualChangeSensor(coordinator, external=True))
        entities.append(MadokaRuntimeSensor(coordinator))
        if energy_enabled:
            entities.extend(
                MadokaEnergySensor(coordinator, description)
                for description in ENERGY_SENSORS
            )
        else:
            _async_remove_energy_sensors(hass, coordinator)
        entities.append(MadokaConnectionSourceSensor(coordinator))
        entities.append(MadokaConnectionStatusSensor(coordinator))
    async_add_entities(entities)


@callback
def _async_remove_energy_sensors(
    hass: HomeAssistant, coordinator: MadokaCoordinator
) -> None:
    """Drop the energy sensors an earlier setup registered for this device."""
    registry = er.async_get(hass)
    for description in ENERGY_SENSORS:
        entity_id = registry.async_get_entity_id(
            "sensor", DOMAIN, f"{coordinator.address}_{description.key}"
        )
        if entity_id is not None:
            registry.async_remove(entity_id)


class MadokaLinkSensor(MadokaEntity, SensorEntity):
    """A diagnostic sensor that does not need the BLE link to answer.

    Signal strength, serving proxy and connection status all come from Home
    Assistant's own Bluetooth bookkeeping or from the coordinator's state, so
    none of them needs a device round-trip. Inheriting the default
    ``available = last_update_success`` made them go unavailable together with
    everything else exactly when they were the only things worth reading — the
    user was left with a wall of "unavailable" and no way to tell "out of
    range" from "bond refused" without opening the logs.
    """

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def available(self) -> bool:
        """Always: this entity reports ABOUT the link, it does not use it."""
        return True


class MadokaLastUpdateSensor(MadokaLinkSensor):
    """Time of the last complete, confirmed device poll."""

    _attr_translation_key = "last_update"
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, coordinator: MadokaCoordinator) -> None:
        super().__init__(coordinator, "last_update")

    @property
    def native_value(self) -> datetime | None:
        return self.coordinator.last_full_update


class MadokaTemperatureSensor(MadokaEntity, SensorEntity):
    """Base representation of a Madoka temperature sensor."""

    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS

    @property
    def available(self) -> bool:
        """A previous measurement remains readable when the link is down."""
        return self.native_value is not None or super().available


class MadokaThermistorSensor(MadokaTemperatureSensor):
    """A unit status thermistor (#162), read every 5 min while enabled.

    Disabled by default: the coordinator only runs the read (about ten round
    trips) when at least one of these entities is enabled.
    """

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: MadokaCoordinator, key: str) -> None:
        super().__init__(coordinator, key)
        self._attr_translation_key = key
        self._attribute = THERMISTOR_SENSORS[key]

    @property
    def native_value(self) -> int | None:
        """Return the last confirmed reading for this probe, if fitted."""
        return self.coordinator.last_thermistors.get(self._attribute)


@dataclass(frozen=True)
class MadokaEnergySensorDescription:
    """Description of one period reported by the Madoka energy counter."""

    key: str
    translation_key: str
    state_class: SensorStateClass | None = None


ENERGY_SENSORS: Final = (
    MadokaEnergySensorDescription(
        "energy_today", "energy_today", SensorStateClass.TOTAL_INCREASING
    ),
    *(
        MadokaEnergySensorDescription(key, key)
        for key in ENERGY_PARAMETERS
        if key != "energy_today"
    ),
)


class MadokaEnergySensor(MadokaEntity, SensorEntity):
    """A consumption total retained by the thermostat itself."""

    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_suggested_display_precision = 1

    def __init__(
        self,
        coordinator: MadokaCoordinator,
        description: MadokaEnergySensorDescription,
    ) -> None:
        super().__init__(coordinator, description.key)
        self._attr_translation_key = description.translation_key
        self._attr_state_class = description.state_class
        self._period = description.key

    @property
    def native_value(self) -> float | None:
        """Return the period total, if the controller supports energy data."""
        energy = (self.coordinator.data or {}).get("energy_consumption", {})
        values = energy.get(self._period)
        return values[0] if values else None


class MadokaIndoorSensor(MadokaTemperatureSensor):
    """Indoor temperature sensor."""

    _attr_translation_key = "indoor_temperature"

    def __init__(self, coordinator: MadokaCoordinator) -> None:
        super().__init__(coordinator, "indoor_temperature")

    @property
    def native_value(self) -> float | None:
        """Return the indoor temperature."""
        return self.coordinator.last_temperatures.get("indoor")


class MadokaOutdoorSensor(MadokaTemperatureSensor):
    """Outdoor temperature sensor."""

    _attr_translation_key = "outdoor_temperature"

    def __init__(self, coordinator: MadokaCoordinator) -> None:
        super().__init__(coordinator, "outdoor_temperature")

    @property
    def native_value(self) -> float | None:
        """Return the outdoor temperature."""
        return self.coordinator.last_temperatures.get("outdoor")


class MadokaErrorCodeSensor(MadokaEntity, SensorEntity):
    """The code of the fault in progress, such as "U4-01"; empty when none.

    The thermostat keeps answering the last recorded code after the fault
    clears, so pymadoka only fills error_code while a fault flag is set. The
    recorded code is kept as the last_error_code attribute.
    """

    _attr_translation_key = "error_code"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: MadokaCoordinator) -> None:
        super().__init__(coordinator, "error_code")

    @property
    def available(self) -> bool:
        return bool(self.coordinator.last_unit_status) or super().available

    @property
    def native_value(self) -> str | None:
        """Return the code of the fault in progress."""
        code: str | None = self.coordinator.last_unit_status.get("error_code")
        return code

    @property
    def extra_state_attributes(self) -> dict[str, str | None] | None:
        """Return the last code the system recorded, even if cleared."""
        status = self.coordinator.last_unit_status
        if not status:
            return None
        return {"last_error_code": status.get("last_error_code")}


class MadokaRssiSensor(MadokaLinkSensor):
    """Bluetooth signal strength of the thermostat, from HA's BLE tracker."""

    _attr_translation_key = "rssi"
    _attr_device_class = SensorDeviceClass.SIGNAL_STRENGTH
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = SIGNAL_STRENGTH_DECIBELS_MILLIWATT
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: MadokaCoordinator) -> None:
        super().__init__(coordinator, "rssi")

    @property
    def native_value(self) -> int | None:
        """Return the RSSI of the last advertisement seen by HA."""
        service_info = bluetooth.async_last_service_info(
            self.hass, self.coordinator.address, connectable=True
        )
        if service_info is None:
            return None
        return service_info.rssi


class MadokaConnectionSourceSensor(MadokaLinkSensor):
    """Which BLE path (ESPHome proxy or local adapter) serves the thermostat.

    While connected, reports the live connection's source scanner. Between
    sessions it remembers that path. At startup it falls back to the preferred
    proxy saved after the last authenticated session.

    Enabled by default: a bond belongs to ONE proxy, so "which proxy" is half
    of every pairing diagnosis, and an entity the user has to go and enable
    first is not available at the moment they need it.
    """

    _attr_translation_key = "connection_source"

    def __init__(self, coordinator: MadokaCoordinator) -> None:
        super().__init__(coordinator, "connection_source")

    def _display_name(self, source: str) -> str:
        """Resolve a proxy source MAC to its scanner name when known."""
        scanner = bluetooth.async_scanner_by_source(self.hass, source)
        return getattr(scanner, "name", None) or source

    @property
    def native_value(self) -> str | None:
        """Return the active or preferred BLE source."""
        connection = self.coordinator.controller.connection
        if connection.connection_status is ConnectionStatus.CONNECTED:
            source = connection.connected_source
            # Since pymadoka-ng 0.3.11 a local adapter usually reports its own
            # address here, like a proxy, and the scanner name resolves it. None
            # is what is left when the backend named no path at all, which under
            # the HA wrapper is the local adapter.
            return self._display_name(source) if source else "Local adapter"
        if last := self.coordinator.last_connection_source:
            return self._display_name(last) if last != "Local adapter" else last
        entry = self.coordinator.config_entry
        preferred = entry.data.get(CONF_PREFERRED_SOURCE) if entry else None
        return self._display_name(preferred) if preferred else None


class MadokaConnectionStatusSensor(MadokaLinkSensor):
    """Why the thermostat is (not) reachable, in one always-readable state.

    A thermostat out of range and a thermostat whose bond
    was refused look identical on the dashboard but need opposite remedies
    (move a proxy / stand at the device and re-pair). This is that
    distinction, without opening the logs.
    """

    _attr_translation_key = "connection_status"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = [
        "connected",
        "retrying",
        "pairing_slow",
        "needs_pairing",
        "not_advertising",
    ]

    def __init__(self, coordinator: MadokaCoordinator) -> None:
        super().__init__(coordinator, "connection_status")
        self._last_report: tuple[str, dict] | None = None
        if coordinator.session is not None:
            self._attr_options = [
                "idle",
                "connecting",
                "connected",
                "busy_or_unreachable",
                "connection_error",
                "authentication_error",
            ]

    async def async_added_to_hass(self) -> None:
        """Remember the initial state that HA writes after setup."""
        await super().async_added_to_hass()
        self._last_report = self.native_value, self.extra_state_attributes

    @callback
    def _handle_coordinator_update(self) -> None:
        """Skip identical reports, including previews and silent refreshes."""
        report = self.native_value, self.extra_state_attributes
        if self._last_report == report:
            return
        self._last_report = report
        super()._handle_coordinator_update()

    @property
    def native_value(self) -> str:
        """Return the most specific diagnosis that currently applies."""
        coordinator = self.coordinator
        if coordinator.session is not None:
            if not coordinator.verbose_connection:
                return coordinator.session.link_result
            return coordinator.session.link
        if (
            self.controller.connection.connection_status is ConnectionStatus.CONNECTED
            and coordinator.last_update_success
        ):
            return "connected"
        # Ordered by how much they are known, not by how bad they are: a
        # proven refusal outranks an inference, which outranks an absence.
        if coordinator.pairing_suspended:
            return "needs_pairing"
        # Only the pairing-timeout verdict says "pairing_slow". The cadence
        # brake also engages on a plain streak of failed polls, and telling the
        # owner of a powered-off thermostat that pairing is slow would send them
        # to re-pair a device that only needs its power back.
        if coordinator.pairing_slow_suspected:
            return "pairing_slow"
        # A BRC1H stops advertising while it is connected, so HA's tracker ages
        # its advert out within minutes of a healthy session. Checking presence
        # before the link state made a CONNECTED device whose poll was failing
        # report "not_advertising" — the exact opposite of the truth, in the one
        # sensor built to tell those two apart.
        if self.controller.connection.connection_status is ConnectionStatus.CONNECTED:
            return "retrying"
        if not bluetooth.async_address_present(
            self.hass, coordinator.address, connectable=True
        ):
            return "not_advertising"
        return "retrying"

    @property
    def extra_state_attributes(self) -> dict:
        """Expose freshness separately from whether the radio is currently in use."""
        c = self.coordinator
        session = c.session
        last = session.last_poll if session else c.last_successful_poll
        failures = session.failures if session else c.fail_count + c.skipped_polls
        attrs: dict = {
            "connection_mode": ON_DEMAND if session else PERSISTENT,
            "last_poll": "failed" if failures else ("success" if last else "pending"),
            "data_stale": session.stale if session else bool(failures or not last),
        }
        if session is not None:
            attrs.update(
                last_action_at=session.last_action_at,
                last_action_result=session.last_action_result,
            )
        # A timestamp or incrementing count alone produces a state_changed
        # event even if the BLE state and all climate readings stayed the same.
        if c.verbose_connection:
            attrs.update(
                last_successful_poll=last,
                consecutive_failed_polls=failures,
                last_error=session.error if session else c.last_poll_error,
            )
        return attrs


class MadokaManualChangeSensor(MadokaEntity, RestoreSensor):
    """Last confirmed manual adjustment, optionally limited to external changes."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, coordinator: MadokaCoordinator, *, external: bool = False) -> None:
        key = "last_external_manual_control" if external else "last_manual_control"
        super().__init__(coordinator, key)
        self._attr_translation_key = key
        self._external = external

    @property
    def suggested_object_id(self) -> str | None:
        """Keep the entity ID suffix independent of the display language."""
        return self._attr_translation_key

    async def async_added_to_hass(self) -> None:
        """Restore only the timestamp. The first read establishes the baseline."""
        await super().async_added_to_hass()
        last = await self.async_get_last_sensor_data()
        if (
            self.native_value is None
            and last is not None
            and isinstance(last.native_value, datetime)
            and last.native_value.tzinfo is not None
        ):
            if self._external:
                self.coordinator.last_external_manual_control = last.native_value
            else:
                self.coordinator.last_manual_control = last.native_value
            self.coordinator.async_update_listeners()

    @property
    def available(self) -> bool:
        """The last detection remains useful while the thermostat is offline."""
        return True

    @property
    def native_value(self) -> datetime | None:
        """Return the detection time, unknown until the first change."""
        if self._external:
            return self.coordinator.last_external_manual_control
        return self.coordinator.last_manual_control


class MadokaRuntimeSensor(MadokaEntity, RestoreSensor):
    """Estimated time the unit has been running (powered on).

    A cumulative counter derived from the poll cadence: each interval the unit
    was on is added. Coarse (poll-interval granularity) but useful for a
    rough usage / energy proxy. Persisted across restarts.
    """

    _attr_translation_key = "operating_time"
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.HOURS
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_suggested_display_precision = 1

    def __init__(self, coordinator: MadokaCoordinator) -> None:
        super().__init__(coordinator, "operating_time")
        self._hours = 0.0
        self._last_ts: datetime | None = None
        self._prev_on = False

    async def async_added_to_hass(self) -> None:
        """Restore the accumulated value and start timing."""
        await super().async_added_to_hass()
        last = await self.async_get_last_sensor_data()
        if last is not None and last.native_value is not None:
            try:
                self._hours = float(str(last.native_value))
            except (TypeError, ValueError):
                self._hours = 0.0
        self._last_ts = dt_util.utcnow()
        self._prev_on = self._is_on()

    def _is_on(self) -> bool:
        ps = self.controller.power_state.status
        return bool(
            self.coordinator.last_update_success
            and (self.coordinator.session is None or not self.coordinator.session.stale)
            and ps is not None and ps.turn_on
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        now = dt_util.utcnow()
        # Attribute the elapsed interval to the state it held at its start.
        if self._last_ts is not None and self._prev_on:
            self._hours += (now - self._last_ts).total_seconds() / 3600
        self._prev_on = self._is_on()
        self._last_ts = now
        super()._handle_coordinator_update()

    @property
    def available(self) -> bool:
        """A cumulative counter stays available through transient failures."""
        return True

    @property
    def native_value(self) -> float:
        """Return accumulated operating hours."""
        return round(self._hours, 3)
