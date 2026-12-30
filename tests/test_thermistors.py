"""Unit status thermistors: read only when enabled, at most every 300 s (#162)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from pymadoka import ConnectionException

from homeassistant.util import dt as dt_util

from custom_components.daikin_madoka.const import THERMISTOR_SCAN_INTERVAL
from custom_components.daikin_madoka.coordinator import MadokaCoordinator

MONO = "custom_components.daikin_madoka.coordinator.monotonic"


def _coordinator(query: AsyncMock | None) -> MadokaCoordinator:
    coordinator = object.__new__(MadokaCoordinator)
    coordinator.last_thermistors = {}
    coordinator.last_temperatures = {}
    coordinator.expected_features = set()
    coordinator.controller = MagicMock()
    coordinator.controller.connection.address = "D0:CF:13:0F:11:F6"
    if query is not None:
        coordinator.thermistors = MagicMock(
            query=query, status=SimpleNamespace(outdoor_air=10)
        )
    return coordinator


async def test_nothing_is_read_without_an_enabled_entity() -> None:
    coordinator = _coordinator(None)
    assert await coordinator._async_read_thermistors()
    assert not coordinator.last_thermistors


async def _poll(coordinator: MadokaCoordinator) -> None:
    coordinator._probes_complete = await coordinator._async_read_thermistors()
    coordinator.confirm_poll({}, dt_util.utcnow())


async def test_a_read_runs_at_most_every_scan_interval() -> None:
    query = AsyncMock()
    coordinator = _coordinator(query)
    with patch(MONO, return_value=1000.0):
        await _poll(coordinator)
    with patch(MONO, return_value=1000.0 + THERMISTOR_SCAN_INTERVAL - 1):
        await _poll(coordinator)
    assert query.await_count == 1
    with patch(MONO, return_value=1000.0 + THERMISTOR_SCAN_INTERVAL):
        await _poll(coordinator)
    assert query.await_count == 2


async def test_a_failed_read_is_retried_next_poll_and_does_not_raise() -> None:
    query = AsyncMock(side_effect=[TimeoutError(), ConnectionException("x"), None])
    coordinator = _coordinator(query)
    with patch(MONO, return_value=1000.0):
        await _poll(coordinator)
        assert not coordinator.last_thermistors
        await _poll(coordinator)
        await _poll(coordinator)
        assert query.await_count == 3
        assert coordinator.last_thermistors["outdoor_air"] == 10


async def test_long_disconnect_and_failed_probe_keep_the_last_reading(freezer) -> None:
    coordinator = _coordinator(AsyncMock(side_effect=[None, TimeoutError(), None]))
    with patch(MONO, return_value=1000.0):
        await _poll(coordinator)
    first = coordinator.last_full_update
    freezer.tick(3600)
    with patch(MONO, return_value=4600.0):
        await _poll(coordinator)
        assert coordinator.last_full_update == first
        assert coordinator.last_thermistors["outdoor_air"] == 10
        coordinator.thermistors.status.outdoor_air = 0
        await _poll(coordinator)
        assert coordinator.last_thermistors["outdoor_air"] == 0
        assert coordinator.last_full_update > first


async def test_partial_probe_keeps_missing_reading_and_retries(freezer) -> None:
    coordinator = _coordinator(AsyncMock())
    with patch(MONO, return_value=1000.0):
        await _poll(coordinator)
    first = coordinator.last_full_update
    freezer.tick(301)
    with patch(MONO, return_value=1301.0):
        coordinator.thermistors.status.outdoor_air = None
        await _poll(coordinator)
        assert coordinator.last_thermistors["outdoor_air"] == 10
        assert coordinator.last_full_update == first
        coordinator.thermistors.status.outdoor_air = -3
        await _poll(coordinator)
        assert coordinator.last_thermistors["outdoor_air"] == -3
        assert coordinator.last_full_update > first
