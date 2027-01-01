"""Base entity for Daikin Madoka."""

from pymadoka import ConnectionException, Controller

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import MadokaCoordinator
from .session import Write


class MadokaEntity(CoordinatorEntity[MadokaCoordinator]):
    """Common base: coordinator-backed, device-grouped, stable unique_id."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: MadokaCoordinator, suffix: str | None = None
    ) -> None:
        """Initialize the entity; suffix=None claims the device unique_id (climate)."""
        super().__init__(coordinator)
        address = coordinator.address
        self._attr_unique_id = address if suffix is None else f"{address}_{suffix}"

    @property
    def controller(self) -> Controller:
        """Return the pymadoka controller."""
        if self.coordinator.session is not None:
            return self.coordinator.session.confirmed
        return self.coordinator.controller

    @property
    def device_info(self) -> DeviceInfo:
        """Return device registry information."""
        return self.coordinator.device_info

    @property
    def _manual_control(self) -> bool:
        """Only direct user service calls count as manual in Home Assistant."""
        context = self._context
        return bool(context and context.user_id and context.parent_id is None)

    async def _async_execute(
        self, action: str, *writes: Write, manual: bool | None = None
    ) -> None:
        """Execute all writes for this action in the same session."""
        if manual is None:
            manual = self._manual_control
        if self.coordinator.session is not None:
            await self.coordinator.session.command(action, lambda _: writes, manual=manual)
            return
        try:
            for key, status in writes:
                feature = getattr(self.controller, key)
                previous = feature.status
                try:
                    await feature.update(status)
                finally:
                    # A failed or cancelled write must not leave the requested
                    # object behind as the reading used when the preview ends.
                    if feature.status is status:
                        feature.status = previous
                self.coordinator.note_write(key, status, manual=manual)
        except (ConnectionAbortedError, ConnectionException, TimeoutError) as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="command_failed",
                translation_placeholders={
                    "action": action,
                    "device": self.coordinator.device_name,
                },
            ) from err
        # Refresh now and again shortly after, so the UI reflects the device
        # applying the command without waiting a full poll interval.
        await self.coordinator.async_boost()
