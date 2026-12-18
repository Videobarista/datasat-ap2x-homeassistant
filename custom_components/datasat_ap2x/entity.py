"""Shared entity base for the Datasat AP20/AP25 integration."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
import logging
from typing import Any

from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo, format_mac
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import Ap2xConnectionError, Ap2xError, Ap2xInvalidArgument
from .const import CONF_MAC, DOMAIN, MANUFACTURER, MODEL
from .coordinator import Ap2xCoordinator

_LOGGER = logging.getLogger(__name__)


class Ap2xEntity(CoordinatorEntity[Ap2xCoordinator]):
    """Base entity that ties every platform to the same device."""

    _attr_has_entity_name = True

    def __init__(self, runtime_data: Any, entry: Any, key: str) -> None:
        """Set up device info and the unique id for this entity."""
        super().__init__(runtime_data.coordinator)
        self._entry = entry
        self._runtime_data = runtime_data
        self._attr_unique_id = f"{entry.unique_id or entry.entry_id}_{key}"
        # The MAC address shows under device info. The one saved by the config flow
        # covers a processor that was switched off when Home Assistant started.
        mac = runtime_data.system.mac or entry.data.get(CONF_MAC)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.unique_id or entry.entry_id)},
            connections={(CONNECTION_NETWORK_MAC, format_mac(mac))} if mac else set(),
            manufacturer=MANUFACTURER,
            model=MODEL,
            name=entry.title,
            sw_version=runtime_data.system.version,
            serial_number=runtime_data.system.serial,
        )

    @property
    def _capabilities(self):
        """Return the commands this unit was found to accept."""
        return self._runtime_data.capabilities

    @property
    def _online(self) -> bool:
        """Return True when the last poll reached the processor."""
        return bool(self.coordinator.data and self.coordinator.data.reachable)

    @property
    def _awake(self) -> bool:
        """Return True when the unit answers and is not in standby."""
        return self._online and self.coordinator.data.power is not False

    @property
    def available(self) -> bool:
        """Entities other than the media player follow the connection state."""
        return super().available and self._awake

    async def _async_send(self, action: Callable[[], Awaitable[Any]], description: str) -> None:
        """Run one command and refresh, tolerating a processor that is switched off.

        Pressing a button while the unit is off is normal in a projection booth,
        so that is logged at debug level. A name that cannot be sent is the
        caller's mistake and is shown to them. Anything else is a real fault.
        """
        host = self.coordinator.client.host
        try:
            await action()
        except Ap2xInvalidArgument as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="invalid_name",
                translation_placeholders={"error": str(err)},
            ) from err
        except Ap2xConnectionError as err:
            _LOGGER.debug("Could not %s: %s is not reachable (%s)", description, host, err)
            return
        except Ap2xError as err:
            _LOGGER.error("Failed to %s on %s: %s", description, host, err)
            return

        await self.coordinator.async_request_refresh()
