"""Media player entity for the Datasat AP20/AP25."""

from __future__ import annotations

import logging

from homeassistant.components.media_player import (
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.const import ATTR_ENTITY_ID, SERVICE_TURN_OFF, SERVICE_TURN_ON
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import Ap2xConfigEntry, Ap2xRuntimeData
from .api import parse_name_list
from .const import (
    CONF_ENABLE_PULSE,
    CONF_FORMATS,
    CONF_POWER_OFF_MACRO,
    CONF_POWER_ON_MACRO,
    CONF_POWER_SWITCH,
    DOMAIN,
    FADER_MAX,
    POWER_SWITCH_DOMAINS,
)
from .entity import Ap2xEntity

_LOGGER = logging.getLogger(__name__)

# One TCP connection to the processor: send one command at a time.
PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: Ap2xConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the media player. The pulse action is registered in async_setup."""
    async_add_entities([Ap2xMediaPlayer(entry.runtime_data, entry)])


class Ap2xMediaPlayer(Ap2xEntity, MediaPlayerEntity):
    """The processor as a media player: volume is the fader, source the format."""

    _attr_name = None
    _attr_device_class = MediaPlayerDeviceClass.RECEIVER

    def __init__(self, runtime_data: Ap2xRuntimeData, entry: Ap2xConfigEntry) -> None:
        """Initialise the media player entity."""
        super().__init__(runtime_data, entry, "media_player")

    @property
    def _formats(self) -> list[str]:
        """Return the format names, read from the unit when it supports listing them."""
        if self._capabilities.format_names:
            return self._capabilities.format_names
        return parse_name_list(self._entry.options.get(CONF_FORMATS, ""))

    @property
    def _power_switch(self) -> str | None:
        """Return the external switch entity that feeds the processor."""
        return self._entry.options.get(CONF_POWER_SWITCH) or None

    @property
    def available(self) -> bool:
        """Stay available while the processor does not answer, and report it as off.

        These processors are switched off at the rack every day. A unit that does
        not answer is off, as Home Assistant shows for a TV that is switched off,
        so a dashboard does not turn red every night. Controls that need an
        answer from the unit (fader, mutes, macros, sensors) are unavailable then.
        """
        return self.coordinator.last_update_success

    @property
    def state(self) -> MediaPlayerState:
        """Report standby and unreachable units as off."""
        return MediaPlayerState.ON if self._awake else MediaPlayerState.OFF

    @property
    def supported_features(self) -> MediaPlayerEntityFeature:
        """Expose the features that this unit and this configuration support.

        The volume and mute controls are only offered while the processor reports
        the fader and the mute state, so the dashboard never shows a slider or a
        mute button that starts from a value nobody read from the unit.
        """
        features = MediaPlayerEntityFeature(0)
        if self.coordinator.data.fader is not None:
            features |= MediaPlayerEntityFeature.VOLUME_SET | MediaPlayerEntityFeature.VOLUME_STEP
        if self.coordinator.data.muted is not None:
            features |= MediaPlayerEntityFeature.VOLUME_MUTE
        if self._formats:
            features |= MediaPlayerEntityFeature.SELECT_SOURCE
        if (
            self._capabilities.power
            or self._power_switch
            or self._entry.options.get(CONF_POWER_ON_MACRO)
        ):
            features |= MediaPlayerEntityFeature.TURN_ON
        if (
            self._capabilities.power
            or self._power_switch
            or self._entry.options.get(CONF_POWER_OFF_MACRO)
        ):
            features |= MediaPlayerEntityFeature.TURN_OFF
        return features

    @property
    def volume_level(self) -> float | None:
        """Return the master fader as a 0.0-1.0 value."""
        fader = self.coordinator.data.fader
        return None if fader is None else fader / FADER_MAX

    @property
    def is_volume_muted(self) -> bool | None:
        """Return the master mute state."""
        return self.coordinator.data.muted

    @property
    def source(self) -> str | None:
        """Return the active format."""
        return self.coordinator.data.format

    @property
    def source_list(self) -> list[str] | None:
        """Return the known format names."""
        return self._formats or None

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        """Expose the fader and, where supported, the volume in dB."""
        fader = self.coordinator.data.fader
        attributes: dict[str, object] = {"fader": None if fader is None else fader / 10}
        volume_db = self.coordinator.data.volume_db
        if volume_db is not None:
            attributes["volume_db"] = -volume_db / 10
        attributes["format_list_source"] = (
            self._capabilities.names_command if self._capabilities.format_names else "options"
        )
        return attributes

    async def async_set_volume_level(self, volume: float) -> None:
        """Set the master fader."""
        level = round(volume * FADER_MAX)
        await self._async_send(lambda: self.coordinator.client.set_fader(level), "set the fader")

    async def async_volume_up(self) -> None:
        """Raise the master fader by one tenth."""
        await self._async_send(lambda: self._async_step_fader(1), "raise the fader")

    async def async_volume_down(self) -> None:
        """Lower the master fader by one tenth."""
        await self._async_send(lambda: self._async_step_fader(-1), "lower the fader")

    async def _async_step_fader(self, delta: int) -> None:
        """Step the fader from its current position, read fresh from the unit.

        The polled value can be out of date: the front panel or another controller
        may have moved the fader since the last poll, and stepping from a stale
        value would make the level jump. When the unit does not report its fader,
        nothing is sent: the caller is told to set an absolute level instead.
        """
        client = self.coordinator.client
        current = await client.get_fader()
        if current is None:
            _LOGGER.debug("Fader position of %s unknown, not stepping", client.host)
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="fader_unknown",
                translation_placeholders={"title": self._entry.title},
            )
        await client.set_fader(current + delta)

    async def async_mute_volume(self, mute: bool) -> None:
        """Mute or unmute the main outputs."""
        await self._async_send(
            lambda: self.coordinator.client.set_muted(mute), "change the mute state"
        )

    async def async_select_source(self, source: str) -> None:
        """Select a format by name; only names the unit or the options list are accepted."""
        if source not in self._formats:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unknown_format",
                translation_placeholders={"format": source[:80]},
            )
        await self._async_send(
            lambda: self.coordinator.client.set_format(source), f"select format '{source}'"
        )

    async def async_pulse(self, gpio: int) -> None:
        """Fire a 250 ms pulse on a GPIO output, if switched on in the options."""
        if not self._entry.options.get(CONF_ENABLE_PULSE, False):
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="pulse_disabled",
                translation_placeholders={"title": self._entry.title},
            )
        await self._async_send(
            lambda: self.coordinator.client.pulse_gpio(gpio), f"pulse GPIO {gpio}"
        )

    async def async_turn_on(self) -> None:
        """Leave standby, using the unit's own power command where available.

        After the external power switch is turned on the unit is still starting
        up, so a processor that does not answer yet is not an error then.
        """
        booting = self._power_switch is not None
        await self._call_power_switch(SERVICE_TURN_ON)

        if self._capabilities.power:
            await self._async_send(
                lambda: self.coordinator.client.set_power(True),
                "leave standby",
                tolerate_offline=booting,
            )

        macro = self._entry.options.get(CONF_POWER_ON_MACRO)
        if macro:
            await self._async_send(
                lambda: self.coordinator.client.run_macro(macro),
                f"run power-on macro '{macro}'",
                tolerate_offline=booting,
            )

        await self.coordinator.async_request_refresh()

    async def async_turn_off(self) -> None:
        """Run the standby macro, put the unit in standby, then cut the mains power.

        With an external power switch, a unit that no longer answers is still
        switched off at the mains, so that is not an error then.
        """
        mains = self._power_switch is not None
        macro = self._entry.options.get(CONF_POWER_OFF_MACRO)
        if macro:
            await self._async_send(
                lambda: self.coordinator.client.run_macro(macro),
                f"run standby macro '{macro}'",
                tolerate_offline=mains,
            )

        if self._capabilities.power:
            await self._async_send(
                lambda: self.coordinator.client.set_power(False),
                "enter standby",
                tolerate_offline=mains,
            )

        await self._call_power_switch(SERVICE_TURN_OFF)
        await self.coordinator.async_request_refresh()

    async def _call_power_switch(self, service: str) -> None:
        """Forward power control to an external switch entity, when configured."""
        entity_id = self._power_switch
        if not entity_id:
            return
        domain = entity_id.split(".", 1)[0]
        if domain not in POWER_SWITCH_DOMAINS:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="invalid_power_switch",
                translation_placeholders={"entity_id": entity_id},
            )
        await self.hass.services.async_call(
            domain, service, {ATTR_ENTITY_ID: entity_id}, blocking=True
        )
