"""Short-lived Madoka connections and atomic publication of confirmed reads."""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from datetime import datetime
from time import monotonic
from typing import TYPE_CHECKING, Any

from pymadoka import Controller, PairingRequiredError
from pymadoka.connection import ConnectionStatus
from pymadoka.errors import DeviceUnreachableError
from pymadoka.feature import FeatureStatus

from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.update_coordinator import UpdateFailed
from homeassistant.util import dt as dt_util

from .const import DOMAIN, POLL_TIMEOUT, STOP_TIMEOUT, TIMEOUT_BACKOFF_INTERVAL_S

if TYPE_CHECKING:
    from .coordinator import MadokaCoordinator

_LOGGER = logging.getLogger(__name__)
Write = tuple[str, FeatureStatus]
Prepare = Callable[[Controller], Sequence[Write]]
QUEUE_TIMEOUT = 30
COMMAND_TIMEOUT = 120


class DemandSession:
    """One device lock covers connection, reads, writes and bounded cleanup.

    Controller.stop() is terminal. A factory keeps all pymadoka state (including
    its response queues) local to one transaction. Entities read only the last
    committed controller, never a partial poll or a write acknowledgement.
    """

    def __init__(
        self, coordinator: "MadokaCoordinator", factory: Callable[[], Controller]
    ) -> None:
        self.coordinator = coordinator
        self.factory = factory
        self.confirmed = coordinator.controller
        self.link = "idle"
        self.last_poll: datetime | None = None
        self.failures = 0
        self.stale = True
        self.error: str | None = None
        self._lock = asyncio.Lock()
        self._tasks: set[asyncio.Task[Any]] = set()
        self._closing = False
        self._retry_after = 0.0
        self._connect_failures = 0
        self._advertise_after = 0.0

    def set_link(self, state: str) -> None:
        """Expose transitions even while the coordinator refresh is pending."""
        self.link = state
        if not self._closing:
            self.coordinator.async_update_listeners()

    def validate_read(self, before: dict[str, Any]) -> None:
        """A swallowed query timeout must never turn a SET into a confirmed GET."""
        current = self.coordinator._feature_statuses()
        required = {"power_state", "operation_mode"}
        if hasattr(self.coordinator.controller, "ventilation"):
            required.add("ventilation")
        else:
            required.update(("set_point", "temperatures"))
        # Optional features vary by indoor unit. Once observed, don't silently
        # lose them. Energy has its own probe/caching schedule.
        required.update(self.coordinator.data or {})
        required.update(before)
        required.difference_update(("energy_consumption", "reset_clean_filter_timer"))
        missing = sorted(
            key
            for key in required
            if key not in current or current[key] is before.get(key)
        )
        if missing:
            raise UpdateFailed(f"Missing fresh replies for {', '.join(missing)}")

    async def _stop(self, controller: Controller) -> None:
        """Wait for a cancelled handshake's orphan disconnect before stop()."""
        try:
            async with asyncio.timeout(STOP_TIMEOUT):
                # 0.7.1 cleanup() cancels its own orphan disconnect. With
                # reconnect=False these are the only background jobs. Read
                # only, until pymadoka 1012ce9 ships with its own drain.
                jobs = getattr(controller.connection, "_bg_tasks", None)
                if isinstance(jobs, set) and jobs:
                    await asyncio.wait(tuple(jobs), timeout=STOP_TIMEOUT / 2)
                await controller.stop()
        except Exception:
            _LOGGER.warning(
                "BLE cleanup failed for %s", self.coordinator.address, exc_info=True
            )
            client = controller.connection.client
            if client is not None:
                async with asyncio.timeout(5):
                    await client.disconnect()
            else:
                raise

    @asynccontextmanager
    async def exclusive(self) -> AsyncIterator[None]:
        """Serialize access, including user-initiated validation during reauth."""
        task = asyncio.current_task()
        assert task is not None
        if self._closing:
            raise UpdateFailed("Entry is unloading")
        self._tasks.add(task)
        try:
            async with asyncio.timeout(QUEUE_TIMEOUT):
                await self._lock.acquire()
            try:
                if self._closing:
                    raise UpdateFailed("Entry is unloading")
                yield
            finally:
                self._lock.release()
        finally:
            self._tasks.discard(task)

    @asynccontextmanager
    async def _operation(self) -> AsyncIterator[Controller]:
        """Expire queued work and keep the lock until cancellation cleanup ends."""
        c = self.coordinator
        async with self.exclusive():
            controller = self.factory()
            controller.info = self.confirmed.info.copy()
            controller.connection.resume_pairing_timeout_rounds(
                c._pairing.timeout_rounds
            )
            energy = c.controller.energy_consumption
            controller.energy_consumption = energy
            if energy is not None:
                energy.connection = controller.connection
            if c.thermistors is not None:
                c.thermistors.connection = controller.connection
            c.controller = controller
            self.set_link("connecting")
            try:
                # The BRC1H stops advertising during a connection. Give a
                # queued action the same grace as upstream Reconnect, with
                # no radio retries and no delay when an advert is present.
                delay = self._advertise_after - monotonic()
                if delay > 0 and not c.advertising:
                    await asyncio.sleep(delay)
                yield controller
            finally:
                had_link = (
                    controller.connection.connection_status
                    is ConnectionStatus.CONNECTED
                )
                cleanup = asyncio.create_task(self._stop(controller))
                try:
                    await asyncio.shield(cleanup)
                except asyncio.CancelledError:
                    await cleanup
                    raise
                finally:
                    if had_link:
                        self._advertise_after = monotonic() + 3
                    c._async_persist_pairing_state()

    def _failed(self, err: BaseException, stage: str) -> None:
        """Keep device data intact and separate reachability from authentication."""
        cause = err.__cause__ or err
        if (
            isinstance(cause, PairingRequiredError)
            or self.coordinator.pairing_suspended
        ):
            state = "authentication_error"
        elif (
            isinstance(cause, (DeviceUnreachableError, TimeoutError))
            or not self.coordinator.advertising
        ):
            state = "busy_or_unreachable"
        else:
            state = "connection_error"
        self.stale = True
        self.error = f"{stage}: {str(err) or type(err).__name__}"[:250]
        self.link = state
        now = monotonic()
        if now >= self._retry_after:
            if self.coordinator.pairing_backoff:
                self._retry_after = now + TIMEOUT_BACKOFF_INTERVAL_S
            elif stage == "connect":
                self._connect_failures += 1
                if self._connect_failures >= 2:
                    self._retry_after = now + 60

    def _commit(self, controller: Controller) -> None:
        self.confirmed = controller
        self._connect_failures = 0
        self.stale = False
        self.error = None
        self.link = "idle"
        self._retry_after = 0.0

    async def poll(self, *, reconnect: bool = False) -> dict:
        """Refresh all features, preserving the previous snapshot on failure."""
        c = self.coordinator
        try:
            async with self._operation() as controller:
                if reconnect:
                    c._clear_pairing_suspension()
                    c.async_clear_backoff()
                    c._async_open_pairing_window()
                try:
                    data = await c._async_update_data_inner()
                finally:
                    if reconnect:
                        c._async_close_pairing_window()
        except asyncio.CancelledError:
            self.stale = True
            self.set_link("idle")
            raise
        except Exception as err:
            self.failures += 1
            self._failed(err, "poll")
            c.async_update_listeners()
            if self.failures == 1 or self.failures % 10 == 0:
                _LOGGER.warning(
                    "Madoka %s poll failed (%d consecutive): %s",
                    c.address,
                    self.failures,
                    self.error,
                )
            if reconnect:
                raise HomeAssistantError(self.error) from err
            if c.data:
                return c.data
            raise UpdateFailed(self.error) from err
        self._commit(controller)
        self.last_poll = dt_util.utcnow()
        self.failures = 0
        return data

    async def reconnect(self) -> None:
        """The explicit button is the only session that opens a pairing window."""
        try:
            data = await self.poll(reconnect=True)
        except HomeAssistantError:
            self.coordinator.async_update_listeners()
            raise
        self.coordinator.async_set_updated_data(data)

    async def command(
        self, action: str, prepare: Prepare, *, read_setpoint: bool = False
    ) -> None:
        """Build from fresh registers, send once and check an independent read."""
        c = self.coordinator
        stage = "connect"
        try:
            async with self._operation() as controller:
                if monotonic() < self._retry_after:
                    raise UpdateFailed("Bluetooth retry backoff is active")
                async with asyncio.timeout(COMMAND_TIMEOUT):
                    await c._async_ensure_connected()
                    self._connect_failures = 0
                    if read_setpoint:
                        stage = "read"
                        await controller.operation_mode.query()
                        await controller.set_point.query()
                    writes = prepare(controller)
                    stage = "write"
                    for key, status in writes:
                        await getattr(controller, key).update(status)
                    stage = "verification"
                    if (
                        controller.connection.connection_status
                        is not ConnectionStatus.CONNECTED
                    ):
                        raise UpdateFailed("Bluetooth disconnected before verification")
                    async with asyncio.timeout(POLL_TIMEOUT):
                        data = await c._async_poll()
                    for key, status in writes:
                        _verify(controller, key, status)
                    stage = "disconnect"
        except asyncio.CancelledError:
            self.stale = True
            self.error = f"{stage}: cancelled"
            self.set_link("idle")
            raise
        except ServiceValidationError:
            self.set_link("idle")
            raise
        except Exception as err:
            self._failed(err, stage)
            c.async_update_listeners()
            _LOGGER.error("Madoka %s could not %s (%s)", c.address, action, self.error)
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="command_unconfirmed",
                translation_placeholders={"action": action, "device": c.device_name},
            ) from err
        self._commit(controller)
        c.async_set_updated_data(data)

    async def shutdown(self) -> None:
        """Prevent new work and drain in-flight and queued operations."""
        self._closing = True
        pending = self._tasks - {asyncio.current_task()}
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.wait(pending, timeout=STOP_TIMEOUT + 6)


def _verify(controller: Controller, key: str, requested: FeatureStatus) -> None:
    """Compare only writable fields. The filter timer itself is write-only."""
    if key == "reset_clean_filter_timer":
        indicator = controller.clean_filter_indicator.status
        if indicator is None or indicator.clean_filter_indicator is not False:
            raise UpdateFailed("Filter indicator reset was not confirmed")
        return
    actual = getattr(controller, key).status
    expected = requested.get_values()
    if key == "set_point":
        # Other parameters echo limits and flags, which the unit can change.
        expected = {k: expected[k] for k in (0x20, 0x21)}
    values = actual.get_values() if actual is not None else {}
    if not expected or any(values.get(k) != v for k, v in expected.items()):
        raise UpdateFailed(f"{key} did not match the requested value")
