"""Session boundaries with real pymadoka controllers and a simulated BRC1H."""

import asyncio
import copy
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from pymadoka import (
    DEVICE_TYPE_VENTILATION,
    ConnectionException,
    Controller,
    FanSpeedEnum,
    FanSpeedStatus,
    OperationModeEnum,
    OperationModeStatus,
    PairingRequiredError,
    PowerStateStatus,
    SetPointStatus,
    VentilationModeEnum,
    VentilationStatus,
)
from pymadoka.connection import ConnectionStatus
from pymadoka.errors import DeviceUnreachableError
from pymadoka.features.clean_filter import CleanFilterIndicatorStatus
from pymadoka.features.display import DisplayStatus
from pymadoka.features.temperatures import TemperaturesStatus
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from homeassistant import config_entries
from homeassistant.components.climate import HVACMode
from homeassistant.const import CONF_SCAN_INTERVAL
from homeassistant.core import Context, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from custom_components.daikin_madoka.binary_sensor import MadokaStaleSensor
from custom_components.daikin_madoka.button import MadokaResetFilterButton
from custom_components.daikin_madoka.climate import DaikinMadokaClimate
from custom_components.daikin_madoka.const import (
    CONF_CONNECTION_MODE,
    CONF_MAC,
    CONF_VERBOSE_CONNECTION,
    DOMAIN,
    ON_DEMAND,
    PERSISTENT,
)
from custom_components.daikin_madoka.coordinator import MadokaCoordinator
from custom_components.daikin_madoka.number import MadokaDisplayNumber
from custom_components.daikin_madoka.sensor import (
    MadokaConnectionSourceSensor,
    MadokaConnectionStatusSensor,
    MadokaIndoorSensor,
    MadokaLastUpdateSensor,
    MadokaManualChangeSensor,
    MadokaOutdoorSensor,
    MadokaThermistorSensor,
)
from custom_components.daikin_madoka.session import CommandOptions
from custom_components.daikin_madoka.util import bonded_paths

MAC = "AA:BB:CC:DD:EE:FF"
BT = "homeassistant.components.bluetooth"


class Device:
    """Simulate the device, including ACKs that do not imply a matching read."""

    def __init__(self):
        self.state = {
            "power_state": PowerStateStatus(False),
            "operation_mode": OperationModeStatus(OperationModeEnum.COOL),
            "set_point": SetPointStatus(25, 20),
            "temperatures": TemperaturesStatus(22, 16),
            "fan_speed": FanSpeedStatus(FanSpeedEnum.HIGH, FanSpeedEnum.HIGH),
            "display": DisplayStatus(1, 2, 3),
            "clean_filter_indicator": CleanFilterIndicatorStatus(True),
        }
        self.events = []
        self.failure = None
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.controllers = []

    def factory(self, *args, **kwargs):
        controller = Controller(
            MAC,
            reconnect=False,
            device_type=DEVICE_TYPE_VENTILATION
            if "ventilation" in self.state
            else "thermostat",
        )
        self.controllers.append(controller)

        async def start():
            self.events.append("start")
            if self.failure == "connecting":
                self.entered.set()
                await self.release.wait()
            if self.failure == "auth":
                raise PairingRequiredError(MAC, reason="rejected")
            if self.failure == "busy":
                raise DeviceUnreachableError(MAC)
            controller.connection.connection_status = ConnectionStatus.CONNECTED

        async def stop():
            self.events.append("stop")
            await Controller.stop(controller)

        async def query(key):
            feature = getattr(controller, key)
            feature.status = copy.deepcopy(self.state[key])
            return feature.status

        async def update():
            self.events.append("poll")
            if controller.energy_consumption is not None:
                await controller.energy_consumption.query()
            for key in self.state:
                if self.failure == "silent" and key == "power_state":
                    continue
                await query(key)
                if self.failure == "partial":
                    raise ConnectionException("lost link")
                if self.failure == "delay":
                    self.entered.set()
                    await self.release.wait()

        async def write(key, status):
            self.events.append(key)
            getattr(controller, key).status = status
            if self.failure == "write":
                raise ConnectionException("write failed")
            if self.failure == "ignored":
                return
            if key == "reset_clean_filter_timer":
                self.state["clean_filter_indicator"] = CleanFilterIndicatorStatus(False)
            else:
                self.state[key] = copy.deepcopy(status)

        for key in [*self.state, "reset_clean_filter_timer"]:
            feature = getattr(controller, key)

            async def read(k=key):
                return await query(k)

            async def send(status, k=key):
                await write(k, status)

            feature.query = read
            feature.update = send
        controller.start = start
        controller.stop = stop
        controller.update = update
        controller.read_info = AsyncMock()
        return controller


@pytest.fixture
async def setup_device(hass):
    device = Device()
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_MAC: MAC})
    entry.add_to_hass(hass)
    token = config_entries.current_entry.set(entry)
    try:
        c = MadokaCoordinator(
            hass,
            device.factory(),
            60,
            session_factory=device.factory,
            command_options=CommandOptions(disconnect_delay=0),
        )
    finally:
        config_entries.current_entry.reset(token)
    entry.runtime_data = {MAC: c}
    with patch(f"{BT}.async_address_present", return_value=True):
        yield device, c, DaikinMadokaClimate(c)
        await c.async_stop_polling()
        c.async_shutdown_extras()


@pytest.mark.parametrize(
    ("key", "changed"),
    [
        ("power_state", PowerStateStatus(True)),
        ("operation_mode", OperationModeStatus(OperationModeEnum.HEAT)),
        ("set_point", SetPointStatus(26, 20)),
        ("set_point", SetPointStatus(25, 19)),
        ("fan_speed", FanSpeedStatus(FanSpeedEnum.HIGH, FanSpeedEnum.LOW)),
        ("fan_speed", FanSpeedStatus(FanSpeedEnum.LOW, FanSpeedEnum.HIGH)),
    ],
)
async def test_manual_changes_use_each_new_baseline(setup_device, freezer, key, changed):
    device, c, climate = setup_device
    sensor = MadokaManualChangeSensor(c)
    await c.async_refresh()
    assert sensor.native_value is None
    original = device.state[key]
    device.state[key] = changed
    device.failure = "partial"
    await c.async_refresh()
    assert sensor.native_value is None
    device.failure = None
    freezer.tick(15)
    await c.async_refresh()
    first = dt_util.utcnow()
    assert sensor.native_value == first == c.session.last_poll
    assert climate.extra_state_attributes["last_manual_control"] == first
    assert climate.extra_state_attributes["last_external_manual_control"] == first

    freezer.tick(30)
    device.state["temperatures"] = TemperaturesStatus(24, 17)
    device.state["display"] = DisplayStatus(2, 2, 3)
    device.state["set_point"].cooling_upperlimit = 31
    await c.async_refresh()
    assert sensor.native_value == first
    device.state[key] = original
    await c.async_refresh()
    assert first < sensor.native_value == dt_util.utcnow()
    assert c.last_external_manual_control == sensor.native_value


@pytest.mark.parametrize("poll", [True, False])
async def test_manual_origin_follows_the_verified_write(setup_device, freezer, poll):
    """Keep the caller's origin while waiting for BLE, including partial reads."""
    device, c, climate = setup_device
    c.session.options = CommandOptions(disconnect_delay=0, poll=poll)
    await c.async_refresh()
    climate.async_set_context(Context(user_id="user"))
    await climate.async_set_temperature(temperature=22, hvac_mode=HVACMode.HEAT)
    first = dt_util.utcnow()
    assert c.last_manual_control == first
    assert c.last_external_manual_control is None

    freezer.tick(15)
    await climate.async_set_temperature(temperature=22)
    assert c.last_manual_control == first
    climate.async_set_context(Context(user_id="user", parent_id="automation"))
    await climate.async_turn_off()
    assert c.last_manual_control == first
    assert c.last_external_manual_control is None
    device.state["power_state"] = PowerStateStatus(True)
    await c.async_refresh()
    assert c.last_manual_control == c.last_external_manual_control == dt_util.utcnow()


@pytest.mark.parametrize("poll", [True, False])
async def test_verified_changes_replace_manual_baseline(setup_device, freezer, poll):
    device, c, climate = setup_device
    c.session.options = CommandOptions(disconnect_delay=0, poll=poll)
    await c.async_refresh()
    device.state["power_state"] = PowerStateStatus(True)
    await c.async_refresh()
    manual = c.last_manual_control
    assert manual is not None
    freezer.tick(10)
    await climate.async_set_temperature(temperature=22, hvac_mode=HVACMode.HEAT)
    await climate.async_set_fan_mode("low")
    await climate.async_turn_off()
    await c.async_refresh()
    assert c.last_manual_control == manual
    assert climate.native_target_temperature == 22
    assert climate.fan_mode == "low"
    assert climate.hvac_mode == HVACMode.OFF
    device.state["power_state"] = PowerStateStatus(True)
    await c.async_refresh()
    assert c.last_manual_control == dt_util.utcnow() > manual


@pytest.mark.parametrize("mode", [ON_DEMAND, PERSISTENT])
@pytest.mark.parametrize("language", ["en", "es"])
async def test_manual_sensor_restores_after_reload(
    hass, mock_bluetooth, hass_admin_user, mode, language
):
    hass.config.language = language
    device = Device()
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_MAC: MAC},
        options={CONF_CONNECTION_MODE: mode},
    )
    entry.add_to_hass(hass)
    with (
        patch("custom_components.daikin_madoka.Controller", device.factory),
        patch("custom_components.daikin_madoka.async_register_card", AsyncMock()),
        patch(f"{BT}.async_address_present", return_value=True),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        c = entry.runtime_data[MAC]
        sensor = er.async_get(hass).async_get_entity_id(
            "sensor", DOMAIN, f"{MAC}_last_manual_control"
        )
        external = er.async_get(hass).async_get_entity_id(
            "sensor", DOMAIN, f"{MAC}_last_external_manual_control"
        )
        if language == "es":
            assert sensor.endswith("_ultimo_control_manual")
            assert external.endswith("_ultimo_control_manual_externo")
        else:
            assert sensor.endswith("_last_manual_control")
            assert external.endswith("_last_external_manual_control")
        assert hass.states.get(sensor).name.endswith(
            "Último control manual" if language == "es" else "Last manual control"
        )
        assert hass.states.get(external).name.endswith(
            "Último control manual externo" if language == "es" else "Last external manual control"
        )
        updated = er.async_get(hass).async_get_entity_id(
            "sensor", DOMAIN, f"{MAC}_last_update"
        )
        assert hass.states.get(updated).state == c.last_full_update.isoformat(
            timespec="seconds"
        )
        entity = hass.states.async_entity_ids("climate")[0]
        assert hass.states.get(sensor).state == "unknown"
        assert hass.states.get(external).state == "unknown"
        await DaikinMadokaClimate(c).async_turn_on()
        await c.async_refresh()
        assert c.last_manual_control is None
        device.state["power_state"] = PowerStateStatus(False)
        await c.async_refresh()
        detected = c.last_manual_control
        assert detected is not None
        # HA timestamp sensors render UTC values with second precision.
        rendered = detected.isoformat(timespec="seconds")
        assert hass.states.get(sensor).state == rendered
        assert hass.states.get(external).state == rendered
        assert hass.states.get(entity).attributes["last_manual_control"] == detected
        await hass.services.async_call(
            "climate",
            "turn_on",
            {"entity_id": entity},
            blocking=True,
            context=Context(user_id=hass_admin_user.id),
        )
        await c.async_refresh()
        local = c.last_manual_control
        assert local > detected == c.last_external_manual_control
        device.state["power_state"] = PowerStateStatus(False)
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.runtime_data[MAC].last_manual_control == local
        attrs = hass.states.get(entity).attributes
        assert attrs["last_manual_control"] == local
        assert attrs["last_external_manual_control"] == detected
        assert hass.states.get(sensor).state == local.isoformat(timespec="seconds")
        assert hass.states.get(external).state == rendered
        assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("mode", [OperationModeEnum.HEAT, OperationModeEnum.COOL])
@pytest.mark.parametrize("limits", [(0, 0), (16, 32), (20, 24)])
async def test_full_temperature_range_when_limits_are_disabled(
    setup_device, mode, limits
):
    """Both ends of a 16–32 °C range survive an independent readback."""
    device, c, climate = setup_device
    device.state["operation_mode"] = OperationModeStatus(mode)
    settings = device.state["set_point"]
    settings.range_enabled = 0
    settings.cooling_lowerlimit = settings.heating_lowerlimit = limits[0]
    settings.cooling_upperlimit = settings.heating_upperlimit = limits[1]
    await c.async_refresh()
    assert (climate.min_temp, climate.max_temp) == (16, 32)
    for target in (16, 32):
        await climate.async_set_temperature(temperature=target)
        assert climate.native_target_temperature == target
        assert c.data["set_point"]["cooling_set_point"] == target
        assert c.data["set_point"]["heating_set_point"] == target
        assert c.data["set_point"]["cooling_lowerlimit"] == limits[0]
        assert c.data["set_point"]["heating_upperlimit"] == limits[1]
        assert not c.data["set_point"]["range_enabled"]


async def test_range_toggle_changes_limits_before_the_next_write(setup_device):
    """On-demand validation uses the fresh range flag even before the next poll."""
    device, c, climate = setup_device
    settings = device.state["set_point"]
    settings.cooling_lowerlimit, settings.cooling_upperlimit = 20, 32
    settings.heating_lowerlimit, settings.heating_upperlimit = 16, 24
    await c.async_refresh()
    assert (climate.min_temp, climate.max_temp) == (16, 32)
    settings.range_enabled = 1
    with pytest.raises(ServiceValidationError):
        await climate.async_set_temperature(temperature=16)
    assert "set_point" not in device.events
    await c.async_refresh()
    assert (climate.min_temp, climate.max_temp) == (20, 32)
    device.state["operation_mode"] = OperationModeStatus(OperationModeEnum.HEAT)
    await c.async_refresh()
    assert (climate.min_temp, climate.max_temp) == (16, 24)
    settings.range_enabled = 0
    await c.async_refresh()
    assert (climate.min_temp, climate.max_temp) == (16, 32)
    await climate.async_set_temperature(temperature=32)
    assert climate.native_target_temperature == 32


async def test_post_write_read_includes_device_adjustments(setup_device):
    """The device can adjust a second setting when a mode is applied."""
    device, c, climate = setup_device
    await c.async_refresh()
    device.state["fan_speed"] = FanSpeedStatus(FanSpeedEnum.HIGH, FanSpeedEnum.LOW)
    await climate.async_set_hvac_mode(HVACMode.HEAT)
    assert climate.fan_mode == "low"
    await c.async_refresh()
    assert c.last_manual_control is None
    device.state["fan_speed"] = FanSpeedStatus(FanSpeedEnum.HIGH, FanSpeedEnum.HIGH)
    await c.async_refresh()
    assert c.last_manual_control == c.session.last_poll


async def test_rejected_command_does_not_hide_later_manual_change(setup_device, freezer):
    device, c, climate = setup_device
    await c.async_refresh()
    climate.async_set_context(Context(user_id="user"))
    device.failure = "ignored"
    first = c.last_full_update
    freezer.tick(15)
    with pytest.raises(HomeAssistantError):
        await climate.async_set_hvac_mode(HVACMode.HEAT)
    assert c.last_full_update == first
    assert c.last_manual_control is None
    assert c.last_external_manual_control is None
    device.failure = None
    device.state["power_state"] = PowerStateStatus(True)
    await c.async_refresh()
    assert c.last_manual_control == c.session.last_poll


async def test_last_update_and_measurements_survive_disconnection(setup_device, freezer):
    device, c, _ = setup_device
    update = MadokaLastUpdateSensor(c)
    indoor = MadokaIndoorSensor(c)
    outdoor = MadokaOutdoorSensor(c)
    probe = MadokaThermistorSensor(c, "thermistor_outdoor_air")
    source = MadokaConnectionSourceSensor(c)
    assert update.native_value is None
    c.thermistors = SimpleNamespace(
        query=AsyncMock(), status=SimpleNamespace(outdoor_air=-2)
    )
    await c.async_refresh()
    first = update.native_value
    assert first == c.session.last_poll == dt_util.utcnow()
    assert c.controller.connection.connection_status is ConnectionStatus.DISCONNECTED
    assert source.native_value == "Local adapter"
    freezer.tick(3600)
    device.state["temperatures"] = TemperaturesStatus(23, 0)
    device.failure = "partial"
    await c.async_refresh()
    assert c.session.stale and update.native_value == first
    assert (indoor.native_value, outdoor.native_value, probe.native_value) == (22, 16, -2)
    assert source.native_value == "Local adapter"
    device.failure = None
    c.thermistors.query.side_effect = TimeoutError
    await c.async_refresh()
    assert update.native_value == first
    assert probe.native_value == -2
    c.thermistors.query.side_effect = None
    c.thermistors.status.outdoor_air = 3
    await c.async_refresh()
    assert (indoor.native_value, outdoor.native_value, probe.native_value) == (23, 0, 3)
    assert update.native_value == dt_util.utcnow() > first


async def test_first_poll_and_recovery(setup_device, caplog):
    device, c, climate = setup_device
    c.verbose_connection = True
    link = MadokaConnectionStatusSensor(c)
    assert set(link.options) == {
        "idle",
        "connecting",
        "connected",
        "busy_or_unreachable",
        "connection_error",
        "authentication_error",
    }
    problem = MadokaStaleSensor(c)
    device.failure = "busy"
    await c.async_refresh()
    assert not climate.available and climate.hvac_mode is None
    assert problem.is_on and link.native_value == "busy_or_unreachable"
    assert c.session.last_poll is None
    assert "1 consecutive" in caplog.text
    device.failure = None
    await c.async_refresh()
    assert climate.available and climate.hvac_mode == HVACMode.OFF
    assert device.events == ["start", "stop", "start", "poll", "stop"]
    assert c.controller.connection.connection_status is ConnectionStatus.DISCONNECTED
    assert not c.controller.connection.reconnect
    assert link.native_value == "idle" and not problem.is_on
    last = c.session.last_poll
    assert last is not None
    device.state["power_state"] = PowerStateStatus(True)
    device.failure = "partial"
    for _ in range(6):
        await c.async_refresh()
    assert climate.available and climate.hvac_mode == HVACMode.OFF
    assert problem.is_on
    assert link.extra_state_attributes["last_successful_poll"] == last
    assert link.extra_state_attributes["consecutive_failed_polls"] == 6
    assert c.pairing_backoff
    device.failure = None
    await c.async_refresh()
    assert climate.hvac_mode == HVACMode.COOL
    assert not problem.is_on and not c.pairing_backoff
    assert c.session.failures == 0 and c.session.error is None


@pytest.mark.parametrize("failure", ["busy", "write", "ignored", "silent", "partial"])
async def test_failed_action_never_publishes_ack(setup_device, failure, caplog):
    device, c, climate = setup_device
    await c.async_refresh()
    previous = c.data
    device.failure = failure
    with pytest.raises(HomeAssistantError, match=".+"):
        await climate.async_turn_on()
    assert c.data is previous and not c.data["power_state"]["turn_on"]
    assert climate.hvac_mode == HVACMode.OFF and climate.available
    assert c.session.stale and c.session.error
    assert c.session.failures == int(failure in ("partial", "silent"))
    assert "could not turn on" in caplog.text
    assert device.events[-1] == "stop"
    assert device.events.count("power_state") == (0 if failure == "busy" else 1)
    device.failure = None
    await climate.async_turn_off()
    assert not c.session.stale and climate.hvac_mode == HVACMode.OFF
    assert device.events[-4:] == ["start", "power_state", "poll", "stop"]


async def test_actions_read_fresh_registers_and_share_a_session(setup_device):
    device, c, climate = setup_device
    await c.async_refresh()
    device.state["set_point"].range_enabled = 1
    device.state["set_point"].cooling_set_point = 28
    await climate.async_set_temperature(temperature=21, hvac_mode=HVACMode.HEAT)
    assert device.events[3:] == [
        "start",
        "operation_mode",
        "power_state",
        "set_point",
        "poll",
        "stop",
    ]
    assert climate.hvac_mode == HVACMode.HEAT
    assert climate.native_target_temperature == 21
    assert c.data["set_point"]["cooling_set_point"] == 28
    await climate.async_set_fan_mode("low")
    assert climate.fan_mode == "low"
    display = MadokaDisplayNumber(c, "contrast", "display_contrast")
    await display.async_set_native_value(10)
    assert display.native_value == 10
    await MadokaResetFilterButton(c).async_press()
    assert not c.data["clean_filter_indicator"]["clean_filter_indicator"]
    await c.async_refresh()
    assert c.last_full_update == c.session.last_poll
    assert not c.session.stale and c._boost_unsub is None
    with pytest.raises(ServiceValidationError):
        await climate.async_set_temperature(temperature=99)
    assert device.events[-2:] == ["start", "stop"]


async def test_pending_preview_and_coalesced_poll(setup_device):
    device, c, climate = setup_device
    await c.async_refresh()
    device.failure = "delay"
    action = asyncio.create_task(climate.async_turn_on())
    await asyncio.wait_for(device.entered.wait(), 2)
    assert climate.hvac_mode == HVACMode.COOL
    assert climate.assumed_state and climate.extra_state_attributes["command_pending"]
    assert not c.data["power_state"]["turn_on"]
    poll = asyncio.create_task(c.async_refresh())
    action2 = asyncio.create_task(climate.async_turn_off())
    await asyncio.sleep(0)
    assert device.events.count("start") == 2
    device.release.set()
    await asyncio.gather(action, action2, poll)
    assert device.events[3:] == [
        "start",
        "power_state",
        "poll",
        "power_state",
        "poll",
        "stop",
    ]
    assert climate.hvac_mode == HVACMode.OFF


@pytest.mark.parametrize("unload", [False, True])
async def test_cancellation_and_unload(setup_device, unload):
    device, c, climate = setup_device
    await c.async_refresh()
    device.failure = "delay"
    action = asyncio.create_task(climate.async_turn_on())
    await asyncio.wait_for(device.entered.wait(), 2)
    if unload:
        queued = asyncio.create_task(climate.async_turn_off())
        await asyncio.sleep(0)
        await c.async_stop_polling()
        assert queued.cancelled()
    else:
        action.cancel()
    with pytest.raises(asyncio.CancelledError):
        await action
    assert device.events[-1] == "stop" and device.events.count("power_state") == 1
    assert climate.hvac_mode == HVACMode.OFF and c.session.stale
    if not unload:
        device.failure = None
        await c.async_refresh()
        assert climate.hvac_mode == HVACMode.COOL
        assert c.last_manual_control is None


async def test_bonded_routes_only(hass):
    def path(source, details):
        return SimpleNamespace(
            scanner=SimpleNamespace(source=source),
            ble_device=SimpleNamespace(details=details),
        )

    paths = [
        path("local", {"props": {"Paired": True}}),
        path("lost", {"props": {"Paired": False}}),
        path("proxy", {}),
        path("unknown", {}),
    ]
    with patch(f"{BT}.async_scanner_devices_by_address", return_value=paths):
        assert bonded_paths(hass, MAC, ["proxy", "lost"]) == ["local", "proxy"]


@pytest.fixture
def expected_lingering_timers():
    # The HA Bluetooth scanner keeps its own advertisement expiry timer.
    return True


async def test_legacy_defaults_and_options_reload(hass, mock_bluetooth):
    device = Device()
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_MAC: MAC},
        title="Madoka",
        options={CONF_CONNECTION_MODE: PERSISTENT},
    )
    entry.add_to_hass(hass)
    with (
        patch("custom_components.daikin_madoka.Controller", device.factory),
        patch("custom_components.daikin_madoka.async_register_card", AsyncMock()),
        patch(f"{BT}.async_address_present", return_value=True),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.runtime_data[MAC].session is None
        assert device.events == ["start", "poll"]
        options = hass.config_entries.options
        form = await options.async_init(entry.entry_id)
        values = form["data_schema"]({})
        assert values[CONF_CONNECTION_MODE] == PERSISTENT
        values.update({CONF_CONNECTION_MODE: ON_DEMAND, CONF_SCAN_INTERVAL: 15})
        form = await options.async_configure(form["flow_id"], values)
        assert form["errors"][CONF_SCAN_INTERVAL] == "demand_interval"
        values[CONF_SCAN_INTERVAL] = 90
        await options.async_configure(form["flow_id"], values)
        await hass.async_block_till_done()
        assert entry.runtime_data[MAC].session is not None
        assert device.events[-4:] == ["stop", "start", "poll", "stop"]
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_real_library_cancellation_during_pairing(setup_device, hass):
    """0.7.1 schedules a disconnect task before publishing the Bleak client."""
    device, c, _ = setup_device
    client = AsyncMock()
    client.is_connected = True

    async def pairing():
        device.entered.set()
        await device.release.wait()

    client.pair.side_effect = pairing
    c.session.factory = lambda: Controller(
        MAC,
        hass=hass,
        reconnect=False,
        candidates_callback=lambda: [SimpleNamespace(details={}, name="Test")],
    )
    with patch("bleak_retry_connector.establish_connection", return_value=client):
        task = asyncio.create_task(c.async_refresh())
        await asyncio.wait_for(device.entered.wait(), 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    client.disconnect.assert_awaited_once()
    assert c.controller.connection.connection_status is ConnectionStatus.DISCONNECTED


async def test_reconnect_is_serialized_and_does_not_leave_pairing_open(setup_device):
    device, c, climate = setup_device
    await c.async_refresh()
    device.failure = "delay"
    action = asyncio.create_task(climate.async_turn_on())
    await asyncio.wait_for(device.entered.wait(), 2)
    reconnect = asyncio.create_task(c.async_reconnect())
    await asyncio.sleep(0)
    assert not c._pairing.pairing_window
    device.release.set()
    await asyncio.gather(action, reconnect)
    assert device.events[-4:] == ["stop", "start", "poll", "stop"]
    assert c.session.link == "idle" and not c._pairing.pairing_window


async def test_expired_command_cannot_run_later(setup_device):
    device, c, climate = setup_device
    device.failure = "delay"
    poll = asyncio.create_task(c.async_refresh())
    await asyncio.wait_for(device.entered.wait(), 2)
    with (
        patch("custom_components.daikin_madoka.session.QUEUE_TIMEOUT", 0),
        pytest.raises(HomeAssistantError),
    ):
        await climate.async_turn_on()
    device.release.set()
    await poll
    assert device.events == ["start", "poll", "stop"]
    assert not c.session.stale


async def test_dual_setpoint_readback(setup_device):
    device, c, climate = setup_device
    device.state["operation_mode"] = OperationModeStatus(OperationModeEnum.AUTO)
    device.state["set_point"].range_enabled = 1
    await c.async_refresh()
    await climate.async_set_temperature(target_temp_low=19, target_temp_high=26)
    assert climate.native_target_temperature_low == 19
    assert climate.native_target_temperature_high == 26


async def test_busy_commands_back_off_and_recover_with_poll(setup_device):
    device, c, climate = setup_device
    await c.async_refresh()
    device.failure = "busy"
    for _ in range(3):
        with pytest.raises(HomeAssistantError):
            await climate.async_turn_on()
    assert device.events.count("start") == 3
    assert "power_state" not in device.events
    device.failure = None
    await c.async_refresh()
    await climate.async_turn_on()
    assert climate.hvac_mode == HVACMode.COOL


async def test_authentication_refusal_suspends_radio(setup_device):
    device, c, _ = setup_device
    device.failure = "auth"
    await c.async_refresh()
    assert c.pairing_suspended
    assert c.session.link == "authentication_error"
    await c.async_refresh()
    assert device.events.count("start") == 1
    assert c.session.stale
    device.failure = None
    await c.async_reconnect()
    assert not c.pairing_suspended
    assert c.session.link == "idle"
    assert device.events.count("start") == 2


async def test_ventilation_preset_and_fan_readback(setup_device):
    device, c, _ = setup_device
    del device.state["fan_speed"]
    device.state["ventilation"] = VentilationStatus(
        VentilationModeEnum.AUTO, FanSpeedEnum.HIGH
    )
    device.state["operation_mode"] = OperationModeStatus(OperationModeEnum.VENTILATION)
    climate = DaikinMadokaClimate(c, "ventilation")
    await c.async_refresh()
    await climate.async_set_preset_mode("bypass")
    assert climate.preset_mode == "bypass"
    await climate.async_set_fan_mode("low")
    assert climate.fan_mode == "low"
    assert device.events.count("start") == device.events.count("stop") == 3
    assert c.last_manual_control is None
    device.state["ventilation"].fan_speed = FanSpeedEnum.HIGH
    await c.async_refresh()
    assert c.last_manual_control == c.session.last_poll


async def test_advertisement_grace_after_release(setup_device):
    _, c, climate = setup_device
    await c.async_refresh()
    with (
        patch(f"{BT}.async_address_present", side_effect=[False, True]),
        patch(
            "custom_components.daikin_madoka.session.asyncio.sleep", AsyncMock()
        ) as wait,
    ):
        await climate.async_turn_on()
    assert 0 < wait.await_args.args[0] <= 3
    assert climate.hvac_mode == HVACMode.COOL


async def test_connection_events_and_live_verbose_option(hass, mock_bluetooth, freezer):
    """Count events published by HA, including attribute-only changes."""
    device = Device()
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_MAC: MAC})
    entry.add_to_hass(hass)
    with (
        patch("custom_components.daikin_madoka.Controller", device.factory),
        patch("custom_components.daikin_madoka.async_register_card", AsyncMock()),
        patch(f"{BT}.async_address_present", return_value=True),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        c = entry.runtime_data[MAC]
        climate = DaikinMadokaClimate(c)
        sensor = er.async_get(hass).async_get_entity_id(
            "sensor", DOMAIN, f"{MAC}_connection_status"
        )
        events = []

        @callback
        def capture(event):
            events.append(event.data["new_state"].state)

        unsubscribe = async_track_state_change_event(hass, sensor, capture)
        assert not c.verbose_connection
        freezer.tick(301)
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        assert device.events.count("poll") == 2
        assert events == []

        # A climate preview and a held link must not leak transient states.
        device.failure = "delay"
        command = asyncio.create_task(climate.async_turn_on())
        await asyncio.wait_for(device.entered.wait(), 2)
        c.async_update_listeners()
        await asyncio.sleep(0)
        assert c.session.link == "connected" and not events
        device.release.set()
        await command
        device.failure = None
        freezer.tick(16)
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        assert c.session.link == "idle"
        assert events == ["idle"]
        attrs = hass.states.get(sensor).attributes
        assert attrs["last_action_result"] == "success"
        assert attrs["last_action_at"] is not None
        assert "last_successful_poll" not in attrs

        events.clear()
        device.failure = "ignored"
        with pytest.raises(HomeAssistantError):
            await climate.async_turn_off()
        await hass.async_block_till_done()
        assert events == ["connection_error"]
        assert hass.states.get(sensor).attributes["last_action_result"] == "failed"
        device.failure = None
        await c.async_refresh()
        await c.async_refresh()
        await hass.async_block_till_done()
        assert events == ["connection_error", "idle"]

        events.clear()
        device.failure = "partial"
        await c.async_refresh()
        await c.async_refresh()
        await hass.async_block_till_done()
        assert events == ["connection_error"]
        assert hass.states.get(sensor).attributes["data_stale"]
        device.failure = None
        await c.async_reconnect()
        await hass.async_block_till_done()
        assert events == ["connection_error", "idle"]
        assert hass.states.get(sensor).attributes["last_action_result"] == "success"

        options = hass.config_entries.options
        form = await options.async_init(entry.entry_id)
        values = form["data_schema"]({})
        values[CONF_VERBOSE_CONNECTION] = True
        await options.async_configure(form["flow_id"], values)
        await hass.async_block_till_done()
        assert entry.runtime_data[MAC] is c and c.verbose_connection
        events.clear()
        freezer.tick(5)
        await c.async_refresh()
        await hass.async_block_till_done()
        assert events[:3] == ["connecting", "connected", "idle"]
        attrs = hass.states.get(sensor).attributes
        assert attrs["last_successful_poll"] == c.session.last_poll
        events.clear()
        await climate.async_turn_off()
        await hass.async_block_till_done()
        assert events[:2] == ["connecting", "connected"]
        unsubscribe()
        assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("mode", [ON_DEMAND, PERSISTENT])
@pytest.mark.parametrize(("field", "value"), [("hvac_mode", "heat"), ("fan_mode", "low")])
async def test_selector_preview_until_readback(hass, mock_bluetooth, mode, field, value):
    """Native climate controls receive the choice before a delayed GET finishes."""
    device = Device()
    device.state["power_state"] = PowerStateStatus(True)
    entry = MockConfigEntry(
        domain=DOMAIN, data={CONF_MAC: MAC}, options={CONF_CONNECTION_MODE: mode}
    )
    entry.add_to_hass(hass)
    with (
        patch("custom_components.daikin_madoka.Controller", device.factory),
        patch("custom_components.daikin_madoka.async_register_card", AsyncMock()),
        patch(f"{BT}.async_address_present", return_value=True),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        entity = hass.states.async_entity_ids("climate")[0]
        device.failure = "delay"
        action = asyncio.create_task(
            hass.services.async_call(
                "climate", f"set_{field}", {"entity_id": entity, field: value}, blocking=True
            )
        )
        try:
            await asyncio.wait_for(device.entered.wait(), 2)
            state = hass.states.get(entity)
            assert state.state == ("heat" if field == "hvac_mode" else "cool")
            assert state.attributes["fan_mode"] == ("low" if field == "fan_mode" else "high")
            assert state.attributes["command_pending"] and state.attributes["assumed_state"]
            assert state.attributes["hvac_mode_pending"] == (field == "hvac_mode")
            assert state.attributes["fan_mode_pending"] == (field == "fan_mode")
            data = entry.runtime_data[MAC].data
            assert data["operation_mode"]["operation_mode"] == OperationModeEnum.COOL
            assert data["fan_speed"]["cooling_fan_speed"] == FanSpeedEnum.HIGH
        finally:
            device.release.set()
            await asyncio.wait_for(action, 3)
        final = hass.states.get(entity)
        assert final.state == state.state
        assert final.attributes["fan_mode"] == state.attributes["fan_mode"]
        assert not final.attributes.get("assumed_state")
        assert not final.attributes["command_pending"]
        assert not final.attributes["hvac_mode_pending"]
        assert not final.attributes["fan_mode_pending"]
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_queued_fan_and_mode_previews_are_independent(setup_device):
    device, c, climate = setup_device
    await c.async_refresh()
    device.failure = "connecting"
    mode = asyncio.create_task(climate.async_set_hvac_mode(HVACMode.HEAT))
    await asyncio.wait_for(device.entered.wait(), 2)
    fan = asyncio.create_task(climate.async_set_fan_mode("low"))
    await asyncio.sleep(0)
    assert climate.hvac_mode == HVACMode.HEAT and climate.fan_mode == "low"
    assert climate.extra_state_attributes["hvac_mode_pending"]
    assert climate.extra_state_attributes["fan_mode_pending"]

    # Reject the fan write after the mode has been independently confirmed.
    def reject_fan():
        if not climate.extra_state_attributes["hvac_mode_pending"]:
            device.failure = "ignored"

    remove = c.async_add_listener(reject_fan)
    device.release.set()
    await mode
    with pytest.raises(HomeAssistantError):
        await fan
    remove()
    assert climate.hvac_mode == HVACMode.HEAT and climate.fan_mode == "high"
    assert not climate.extra_state_attributes["command_pending"]
    assert not climate.assumed_state


async def test_default_entry_and_held_link_unload(hass, mock_bluetooth):
    assert await async_setup_component(hass, "homeassistant", {})
    device = Device()
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_MAC: MAC}, title="Madoka")
    entry.add_to_hass(hass)
    with (
        patch("custom_components.daikin_madoka.Controller", device.factory),
        patch("custom_components.daikin_madoka.async_register_card", AsyncMock()),
        patch(f"{BT}.async_address_present", return_value=True),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        c = entry.runtime_data[MAC]
        assert c.update_interval == timedelta(seconds=300)
        assert c.session.options == CommandOptions()
        assert c.sync_on_open and not c.energy_enabled
        assert device.events == ["start", "poll", "stop"]
        entity = hass.states.async_entity_ids("climate")[0]
        # Both views use the same official refresh action without pairing.
        await hass.services.async_call(
            "homeassistant", "update_entity", {"entity_id": entity}, blocking=True
        )
        assert device.events == ["start", "poll", "stop"] * 2
        device.failure = "connecting"
        power = asyncio.create_task(
            hass.services.async_call(
                "climate", "turn_on", {"entity_id": entity}, blocking=True
            )
        )
        await asyncio.wait_for(device.entered.wait(), 2)
        state = hass.states.get(entity)
        assert state.state == "cool" and state.attributes["command_pending"]
        assert (
            state.attributes["assumed_state"]
            and state.attributes["madoka_sync_on_open"]
        )
        device.release.set()
        await power
        assert not hass.states.get(entity).attributes["command_pending"]
        assert c.session.link == "connected"
        assert await hass.config_entries.async_unload(entry.entry_id)
        assert device.events[-1] == "stop" and c.session._cancel_idle is None


async def test_idle_deadline_moves_after_each_change(setup_device, hass, freezer):
    device, c, climate = setup_device
    c.session.options = CommandOptions()
    await c.async_refresh()
    initial = c.session.last_poll
    freezer.tick(5)
    await climate.async_turn_on()
    assert c.session.last_poll > initial
    freezer.tick(10)
    await climate.async_set_temperature(temperature=22)
    assert c.session.link == "connected"
    assert device.events.count("start") == 2
    freezer.tick(6)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert device.events.count("stop") == 1
    freezer.tick(10)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert c.session.link == "idle"
    assert device.events.count("stop") == 2


async def test_failed_second_write_preserves_first_confirmation(setup_device):
    device, c, climate = setup_device
    c.session.options = CommandOptions()
    await c.async_refresh()
    await climate.async_turn_on()
    last = c.session.last_poll
    device.failure = "write"
    with pytest.raises(HomeAssistantError):
        await climate.async_turn_off()
    assert climate.hvac_mode == HVACMode.COOL
    assert (
        not climate.assumed_state
        and not climate.extra_state_attributes["command_pending"]
    )
    assert c.session.stale and c.session.last_poll == last
    assert c.data["power_state"]["turn_on"]
    assert device.events.count("start") == 2
    assert device.events[-1] == "stop" and c.session._cancel_idle is None


@pytest.mark.parametrize("poll", [False, True])
async def test_change_only_moves_timer_after_full_poll(
    setup_device, hass, freezer, poll
):
    device, c, climate = setup_device
    c.session.options = CommandOptions(disconnect_delay=0, poll=poll)
    unsub = c.async_add_listener(lambda: None)
    try:
        await c.async_refresh()
        first = c.session.last_poll
        freezer.tick(35)
        await climate.async_turn_on()
        assert climate.hvac_mode == HVACMode.COOL
        assert c.data["power_state"]["turn_on"]
        assert (c.session.last_poll > first) == poll
        assert MadokaLastUpdateSensor(c).native_value == c.session.last_poll
        assert device.events.count("poll") == 1 + int(poll)
        freezer.tick(27)
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        assert device.events.count("start") == (2 if poll else 3)
        if poll:
            freezer.tick(35)
            async_fire_time_changed(hass)
            await hass.async_block_till_done()
            assert device.events.count("start") == 3
    finally:
        unsub()


async def test_connect_disabled_and_partial_verification(setup_device):
    device, c, climate = setup_device
    c.session.options = CommandOptions(connect=False, poll=False)
    await c.async_refresh()
    with pytest.raises(ServiceValidationError):
        await climate.async_turn_on()
    assert not c.session.stale and device.events.count("start") == 1
    assert climate.hvac_mode == HVACMode.OFF
    device.failure = "delay"
    poll = asyncio.create_task(c.async_refresh())
    await asyncio.wait_for(device.entered.wait(), 2)
    action = asyncio.create_task(climate.async_turn_on())
    await asyncio.sleep(0)
    device.release.set()
    await asyncio.gather(poll, action)
    assert climate.hvac_mode == HVACMode.COOL
    assert device.events.count("start") == 2
    device.failure = "ignored"
    with pytest.raises(HomeAssistantError):
        await climate.async_turn_off()
    assert climate.hvac_mode == HVACMode.COOL and c.session.stale
    assert device.events[-1] == "stop"


@pytest.mark.parametrize("failed", [False, True])
async def test_adjust_while_connecting(setup_device, failed):
    device, c, climate = setup_device
    c.session.options = CommandOptions()
    await c.async_refresh()
    device.failure = "connecting"
    power = asyncio.create_task(climate.async_set_hvac_mode(HVACMode.HEAT))
    await asyncio.wait_for(device.entered.wait(), 2)
    assert (
        climate.hvac_mode == HVACMode.HEAT and climate.native_target_temperature == 20
    )
    temp = asyncio.create_task(climate.async_set_temperature(temperature=23))
    await asyncio.sleep(0)
    assert climate.native_target_temperature == 23 and climate.assumed_state
    assert not c.data["power_state"]["turn_on"]
    device.failure = "ignored" if failed else None
    device.release.set()
    results = await asyncio.gather(power, temp, return_exceptions=True)
    assert not climate.assumed_state
    if failed:
        assert all(isinstance(exc, HomeAssistantError) for exc in results)
        assert climate.hvac_mode == HVACMode.OFF
        assert climate.native_target_temperature == 25
        assert "set_point" not in device.events
    else:
        assert results == [None, None]
        assert climate.hvac_mode == HVACMode.HEAT
        assert climate.native_target_temperature == 23
        assert device.events.count("start") == 2


async def test_energy_due_only_during_full_reads(setup_device, freezer):
    device, c, climate = setup_device
    c.async_apply_energy_enabled(True)
    energy = c.controller.energy_consumption
    c.session.options = CommandOptions()
    sent = []

    async def reply(command, payload):
        if len(payload) == 3:
            return bytearray()
        sent.append(payload[0])
        return bytearray((11, 0, 1, 32, payload[0], 4, 123, 0, 0, 0))

    energy._send_command = reply
    with patch.object(energy, "_current_period_day", return_value=1) as day:
        await c.async_refresh()
        assert len(sent) == 6
        freezer.tick(299)
        await climate.async_turn_on()
        assert len(sent) == 6
        freezer.tick(1)
        await climate.async_turn_off()
        assert sent[6:] == [sent[0]]
        day.return_value = 2
        await c.async_refresh()
        assert sent[7:] == sent[1:6]
        assert device.events.count("start") == 2
