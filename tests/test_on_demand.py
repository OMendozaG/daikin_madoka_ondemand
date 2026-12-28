"""Session boundaries with real pymadoka controllers and a simulated BRC1H."""

import asyncio
import copy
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
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant import config_entries
from homeassistant.components.climate import HVACMode
from homeassistant.const import CONF_SCAN_INTERVAL
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from custom_components.daikin_madoka.binary_sensor import MadokaStaleSensor
from custom_components.daikin_madoka.button import MadokaResetFilterButton
from custom_components.daikin_madoka.climate import DaikinMadokaClimate
from custom_components.daikin_madoka.const import (
    CONF_CONNECTION_MODE,
    CONF_MAC,
    DOMAIN,
    ON_DEMAND,
    PERSISTENT,
)
from custom_components.daikin_madoka.coordinator import MadokaCoordinator
from custom_components.daikin_madoka.number import MadokaDisplayNumber
from custom_components.daikin_madoka.sensor import MadokaConnectionStatusSensor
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
            hass, device.factory(), 60, session_factory=device.factory
        )
    finally:
        config_entries.current_entry.reset(token)
    entry.runtime_data = {MAC: c}
    with patch(f"{BT}.async_address_present", return_value=True):
        yield device, c, DaikinMadokaClimate(c)
        await c.async_stop_polling()
        c.async_shutdown_extras()


async def test_first_poll_and_recovery(setup_device, caplog):
    device, c, climate = setup_device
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
    assert not c.session.stale and c._boost_unsub is None
    with pytest.raises(ServiceValidationError):
        await climate.async_set_temperature(temperature=99)
    assert device.events[-2:] == ["start", "stop"]


async def test_no_interleaving_and_no_optimistic_state(setup_device):
    device, c, climate = setup_device
    await c.async_refresh()
    device.failure = "delay"
    action = asyncio.create_task(climate.async_turn_on())
    await asyncio.wait_for(device.entered.wait(), 2)
    assert climate.hvac_mode == HVACMode.OFF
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
        "stop",
        "start",
        "poll",
        "stop",
        "start",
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
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_MAC: MAC}, title="Madoka")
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
