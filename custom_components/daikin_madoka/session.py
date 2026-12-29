"""Short-lived Madoka connections and atomic publication of confirmed reads."""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from copy import copy
from dataclasses import dataclass
from datetime import datetime
from time import monotonic
from typing import TYPE_CHECKING, Any

from pymadoka import Controller, PairingRequiredError
from pymadoka.connection import ConnectionStatus
from pymadoka.errors import DeviceUnreachableError
from pymadoka.feature import Feature, FeatureStatus

from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    DEFAULT_DISCONNECT_DELAY,
    DOMAIN,
    POLL_TIMEOUT,
    STOP_TIMEOUT,
    TIMEOUT_BACKOFF_INTERVAL_S,
)

if TYPE_CHECKING:
    from .coordinator import MadokaCoordinator

_LOGGER = logging.getLogger(__name__)
Write = tuple[str, FeatureStatus]
Prepare = Callable[[Controller], Sequence[Write]]
QUEUE_TIMEOUT = 30
COMMAND_TIMEOUT = 120


@dataclass(frozen=True)
class CommandOptions:
    """Policy for a group of consecutive writes."""

    connect: bool = True
    disconnect_delay: int = DEFAULT_DISCONNECT_DELAY
    poll: bool = True


class DemandSession:
    """One device lock covers connection, reads, writes and bounded cleanup.

    Controller.stop() is terminal. A factory keeps all pymadoka state (including
    its response queues) local to one connection. Entities read only the last
    committed controller, never a partial poll or a write acknowledgement.
    """

    def __init__(
        self,
        coordinator: "MadokaCoordinator",
        factory: Callable[[], Controller],
        options: CommandOptions,
    ) -> None:
        self.coordinator = coordinator
        self.factory = factory
        self.options = options
        self._active: Controller | None = None
        self._cancel_idle: Callable[[], None] | None = None
        self._idle_until = 0.0
        self._waiting_commands = 0
        self._revision = 0
        self.confirmed = coordinator.controller
        self.link = "idle"
        # A climate preview or another listener can refresh entities mid-poll.
        # Keep the published outcome independent of the live BLE connection.
        self.link_result = "idle"
        self.last_action_result: str | None = None
        self.last_action_at: datetime | None = None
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
        """Only detailed diagnostics need notifications for BLE transitions."""
        self.link = state
        if self.coordinator.verbose_connection and not self._closing:
            self.coordinator.async_update_listeners()

    def _finish_action(self, result: str) -> None:
        """Publish the outcome with the next data or error notification."""
        self.last_action_result = result
        self.last_action_at = dt_util.utcnow()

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

    def _disarm(self) -> None:
        if self._cancel_idle is not None:
            self._cancel_idle()
            self._cancel_idle = None

    async def release(self) -> None:
        """Stop the current controller once, under exclusive access."""
        self._disarm()
        self._idle_until = 0.0
        controller, self._active = self._active, None
        if controller is None:
            return
        had_link = controller.connection.connection_status is ConnectionStatus.CONNECTED
        cleanup = asyncio.create_task(self._stop(controller))
        try:
            await asyncio.shield(cleanup)
        except asyncio.CancelledError:
            await cleanup
            raise
        finally:
            if had_link:
                self._advertise_after = monotonic() + 3
            if self.link in ("connecting", "connected"):
                self.set_link("idle")

    def _arm_idle(self, delay: float) -> None:
        """A callback already dispatched before a new action must do nothing."""

        async def expire(_now: datetime) -> None:
            async with self._lock:
                if self._closing or self._cancel_idle is not cancel:
                    return
                try:
                    await self.release()
                except Exception as err:
                    _LOGGER.exception("Could not release %s", self.coordinator.address)
                    self._failed(err, "disconnect")
                    self.coordinator.async_update_listeners()

        cancel = async_call_later(self.coordinator.hass, delay, expire)
        self._cancel_idle = cancel

    def _new_controller(self) -> Controller:
        c = self.coordinator
        controller = self.factory()
        controller.info = self.confirmed.info.copy()
        controller.connection.resume_pairing_timeout_rounds(c._pairing.timeout_rounds)
        energy = c.controller.energy_consumption
        controller.energy_consumption = energy
        if energy is not None:
            energy.connection = controller.connection
        if c.thermistors is not None:
            c.thermistors.connection = controller.connection
        c.controller = controller
        return controller

    @asynccontextmanager
    async def _operation(self, *, command: bool = False) -> AsyncIterator[Controller]:
        """Borrow an existing link or create one. Caller holds the device lock."""
        c = self.coordinator
        self._disarm()
        if self._active is not None and (
            self._active.connection.connection_status is not ConnectionStatus.CONNECTED
        ):
            await self.release()
        fresh = self._active is None
        if fresh:
            if command and not self.options.connect:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="connect_disabled"
                )
            self._active = self._new_controller()
            self.set_link("connecting")
        controller = self._active
        assert controller is not None
        try:
            if fresh:
                delay = self._advertise_after - monotonic()
                if delay > 0 and not c.advertising:
                    await asyncio.sleep(delay)
            yield controller
        except BaseException:
            await self.release()
            raise
        else:
            if command:
                self._idle_until = monotonic() + self.options.disconnect_delay
            delay = max(0.0, self._idle_until - monotonic())
            if not self._closing and (delay or self._waiting_commands):
                self._arm_idle(delay)
            else:
                await self.release()
        finally:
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
        self.link_result = state
        now = monotonic()
        if now >= self._retry_after:
            if self.coordinator.pairing_backoff:
                self._retry_after = now + TIMEOUT_BACKOFF_INTERVAL_S
            elif stage == "connect":
                self._connect_failures += 1
                if self._connect_failures >= 2:
                    self._retry_after = now + 60

    def _commit(self, controller: Controller, *, keys: set[str] | None = None) -> None:
        # A reused controller replaces Feature.status on each SET/GET. Isolate
        # the feature wrappers so even a failed second SET cannot leak an ACK.
        snapshot = copy(controller if keys is None else self.confirmed)
        for key, feature in vars(controller).items():
            if isinstance(feature, Feature) and (keys is None or key in keys):
                setattr(snapshot, key, copy(feature))
        snapshot.status = {
            key: vars(feature.status).copy()
            for key, feature in vars(snapshot).items()
            if isinstance(feature, Feature) and feature.status is not None
        }
        self.confirmed = snapshot
        self.link_result = "idle"
        self._connect_failures = 0
        self._retry_after = 0.0
        now = dt_util.utcnow()
        fresh = snapshot.status
        if keys is not None:
            fresh = {key: fresh[key] for key in keys}
        self.coordinator.observe_settings(fresh, now)
        if keys is None:
            self.stale = False
            self.error = None
            self.last_poll = now
            self.failures = 0
            self._revision += 1

    def _record_failed_poll(self) -> None:
        """Count failed scheduled and post-write reads alike."""
        self.failures += 1
        if self.failures == 1 or self.failures % 10 == 0:
            _LOGGER.warning(
                "Madoka %s poll failed (%d consecutive): %s",
                self.coordinator.address,
                self.failures,
                self.error,
            )

    async def poll(self, *, reconnect: bool = False) -> dict:
        """A verified full read also satisfies a poll queued behind that write."""
        c = self.coordinator
        revision = self._revision
        try:
            async with self.exclusive():
                if reconnect:
                    await self.release()
                elif self._revision != revision:
                    return c.data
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
                self._commit(controller)
                if reconnect:
                    self._finish_action("success")
                return data
        except asyncio.CancelledError:
            if self._active is None:
                self.stale = True
                self.link = "idle"
                if not self._closing:
                    if reconnect:
                        self._finish_action("cancelled")
                    c.async_update_listeners()
            raise
        except Exception as err:
            self._failed(err, "poll")
            self._record_failed_poll()
            if reconnect:
                self._finish_action("failed")
            c.async_update_listeners()
            if reconnect:
                raise HomeAssistantError(self.error) from err
            if c.data:
                return c.data
            raise UpdateFailed(self.error) from err

    async def reconnect(self) -> None:
        """The explicit button is the only session that opens a pairing window."""
        data = await self.poll(reconnect=True)
        self.coordinator.async_set_updated_data(data)

    async def _read_changes(
        self, controller: Controller, writes: Sequence[Write]
    ) -> tuple[dict, set[str]]:
        """Verify only the modified registers, preserving the other readings."""
        keys = {
            "clean_filter_indicator" if key == "reset_clean_filter_timer" else key
            for key, _ in writes
        }
        data = dict(self.coordinator.data or {})
        for key in keys:
            feature = getattr(controller, key)
            previous = feature.status
            await feature.query()
            if feature.status is None or feature.status is previous:
                raise UpdateFailed(f"Missing fresh reply for {key}")
            data[key] = vars(feature.status).copy()
        return data, keys

    async def command(
        self, action: str, prepare: Prepare, *, read_setpoint: bool = False
    ) -> None:
        """Build from fresh registers, send once and check an independent read."""
        c = self.coordinator
        stage = "connect"
        self._waiting_commands += 1
        waiting = True
        try:
            async with self.exclusive():
                self._waiting_commands -= 1
                waiting = False
                async with self._operation(command=True) as controller:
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
                            c.note_write(key, status)
                        stage = "verification"
                        if (
                            controller.connection.connection_status
                            is not ConnectionStatus.CONNECTED
                        ):
                            raise UpdateFailed(
                                "Bluetooth disconnected before verification"
                            )
                        keys = None
                        async with asyncio.timeout(POLL_TIMEOUT):
                            if self.options.poll:
                                stage = "verification poll"
                                data = await c._async_update_data_inner()
                                stage = "verification"
                            else:
                                data, keys = await self._read_changes(
                                    controller, writes
                                )
                        try:
                            for key, status in writes:
                                _verify(controller, key, status)
                        except UpdateFailed:
                            # A combined command can be applied only in part.
                            for key, _ in writes:
                                c.discard_mismatched_write(
                                    key, getattr(controller, key).status
                                )
                            raise
                        stage = "disconnect"
                self._commit(controller, keys=keys)
                self._finish_action("success")
                if keys is None:
                    c.async_set_updated_data(data)
                else:
                    # Only a full refresh may move HA's next polling deadline.
                    c.data = data
                    c.async_update_listeners()
        except asyncio.CancelledError:
            if not waiting:
                self.stale = True
                self.error = f"{stage}: cancelled"
                self.link = "idle"
                if not self._closing:
                    self._finish_action("cancelled")
                    c.async_update_listeners()
            raise
        except ServiceValidationError:
            self._finish_action("failed")
            c.async_update_listeners()
            raise
        except Exception as err:
            self._failed(err, stage)
            self._finish_action("failed")
            if stage == "verification poll":
                self._record_failed_poll()
            c.async_update_listeners()
            _LOGGER.error("Madoka %s could not %s (%s)", c.address, action, self.error)
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="command_unconfirmed",
                translation_placeholders={"action": action, "device": c.device_name},
            ) from err
        finally:
            if waiting:
                self._waiting_commands -= 1

    async def shutdown(self) -> None:
        """Prevent new work and drain in-flight and queued operations."""
        self._closing = True
        self._disarm()
        pending = self._tasks - {asyncio.current_task()}
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.wait(pending, timeout=STOP_TIMEOUT + 6)
        async with self._lock:
            await self.release()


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
