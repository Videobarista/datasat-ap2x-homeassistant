"""Tests for entity names, availability, logging and failing actions."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pytest_homeassistant.common import MockConfigEntry, async_mock_service

from custom_components.datasat_ap2x.api import Ap2xAuthError, Ap2xConnectionError, Ap2xError
from custom_components.datasat_ap2x.const import (
    CONF_POWER_OFF_MACRO,
    CONF_POWER_ON_MACRO,
    CONF_POWER_SWITCH,
    DOMAIN,
)
from homeassistant.components.button import DOMAIN as BUTTON_DOMAIN, SERVICE_PRESS
from homeassistant.components.media_player import (
    DOMAIN as MEDIA_PLAYER_DOMAIN,
    MediaPlayerEntityFeature,
)
from homeassistant.components.number import ATTR_VALUE, DOMAIN as NUMBER_DOMAIN, SERVICE_SET_VALUE
from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN
from homeassistant.config_entries import SOURCE_REAUTH
from homeassistant.const import (
    ATTR_ENTITY_ID,
    ATTR_FRIENDLY_NAME,
    ATTR_SUPPORTED_FEATURES,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    Platform,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er

from .conftest import MAC, TITLE, make_capabilities

POWER_SWITCH = "input_boolean.rack_power"


def _entity_id(hass: HomeAssistant, platform: str, key: str) -> str:
    """Look up an entity id by the unique id the integration gives it."""
    entity_id = er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{MAC}_{key}")
    assert entity_id is not None, f"no {platform} entity with key {key}"
    return entity_id


async def _setup(hass: HomeAssistant, entry: MockConfigEntry, options: dict | None = None) -> None:
    """Add the entry, apply options, and set it up."""
    entry.add_to_hass(hass)
    if options:
        hass.config_entries.async_update_entry(entry, options=options)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _unload(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Unload the entry again."""
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


@pytest.mark.parametrize(
    ("platform", "key", "name"),
    [
        (Platform.NUMBER, "fader", "Master fader"),
        (Platform.NUMBER, "monitor_level", "Monitor level"),
        (Platform.SWITCH, "mute", "Mute"),
        (Platform.SWITCH, "monitor_mute", "Monitor mute"),
        (Platform.SWITCH, "screensaver", "Screensaver"),
        (Platform.BUTTON, "macro_format_1", "Macro FORMAT_1"),
        (Platform.SENSOR, "temp_h331", "H331 temperature"),
        (Platform.SENSOR, "ip_address", "IP address"),
        (Platform.BINARY_SENSOR, "connectivity", "Connection"),
        (Platform.BINARY_SENSOR, "volts_h336", "H336 supply fault"),
        (Platform.BINARY_SENSOR, "cpu_power", "CPU supply fault"),
        (Platform.BINARY_SENSOR, "phantom_power", "Phantom power"),
    ],
)
async def test_entity_names_are_translated(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_config_entry: MockConfigEntry,
    platform: Platform,
    key: str,
    name: str,
) -> None:
    """Entity names come from the translations, with board and macro names filled in."""
    await _setup(hass, mock_config_entry)
    state = hass.states.get(_entity_id(hass, platform, key))
    assert state.attributes[ATTR_FRIENDLY_NAME] == f"{TITLE} {name}"
    await _unload(hass, mock_config_entry)


async def test_last_seen_disabled_by_default(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """The last-seen timestamp changes every poll, so it starts disabled."""
    await _setup(hass, mock_config_entry)
    entry = er.async_get(hass).async_get(_entity_id(hass, Platform.SENSOR, "last_seen"))
    assert entry.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    await _unload(hass, mock_config_entry)


async def test_unavailable_is_logged_once(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Going offline and coming back are logged once each, at info level."""
    await _setup(hass, mock_config_entry)
    coordinator = mock_config_entry.runtime_data.coordinator
    mute = _entity_id(hass, Platform.SWITCH, "mute")

    mock_client.get_fader.side_effect = Ap2xConnectionError("no route to host")
    await coordinator.async_refresh()
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(mute).state == STATE_UNAVAILABLE
    offline = [r for r in caplog.records if "is not reachable" in r.getMessage()]
    assert [r.levelname for r in offline] == ["INFO"]

    mock_client.get_fader.side_effect = None
    await coordinator.async_refresh()
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(mute).state == STATE_OFF
    back = [r for r in caplog.records if "is reachable again" in r.getMessage()]
    assert [r.levelname for r in back] == ["INFO"]
    await _unload(hass, mock_config_entry)


async def test_refused_password_while_polling_starts_reauth(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """A password that stops working while running asks the user for the new one."""
    await _setup(hass, mock_config_entry)
    coordinator = mock_config_entry.runtime_data.coordinator
    mock_client.get_fader.side_effect = Ap2xAuthError("SECERR")
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress()
    assert [flow["context"]["source"] for flow in flows] == [SOURCE_REAUTH]
    await _unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("platform", "domain", "service", "key", "data", "method"),
    [
        (Platform.SWITCH, SWITCH_DOMAIN, SERVICE_TURN_ON, "mute", {}, "set_muted"),
        (Platform.SWITCH, SWITCH_DOMAIN, SERVICE_TURN_OFF, "mute", {}, "set_muted"),
        (Platform.SWITCH, SWITCH_DOMAIN, SERVICE_TURN_ON, "monitor_mute", {}, "set_monitor_muted"),
        (Platform.SWITCH, SWITCH_DOMAIN, SERVICE_TURN_OFF, "monitor_mute", {}, "set_monitor_muted"),
        (Platform.SWITCH, SWITCH_DOMAIN, SERVICE_TURN_ON, "screensaver", {}, "set_screensaver"),
        (Platform.SWITCH, SWITCH_DOMAIN, SERVICE_TURN_OFF, "screensaver", {}, "set_screensaver"),
        (
            Platform.NUMBER,
            NUMBER_DOMAIN,
            SERVICE_SET_VALUE,
            "monitor_level",
            {ATTR_VALUE: 40},
            "set_monitor_level",
        ),
        (Platform.BUTTON, BUTTON_DOMAIN, SERVICE_PRESS, "macro_format_1", {}, "run_macro"),
    ],
)
async def test_refused_command_fails_the_action(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_config_entry: MockConfigEntry,
    platform: Platform,
    domain: str,
    service: str,
    key: str,
    data: dict,
    method: str,
) -> None:
    """A command the processor refuses fails the action with a translated message."""
    await _setup(hass, mock_config_entry)
    getattr(mock_client, method).side_effect = Ap2xError("ERR")
    with pytest.raises(HomeAssistantError) as caught:
        await hass.services.async_call(
            domain,
            service,
            {ATTR_ENTITY_ID: _entity_id(hass, platform, key), **data},
            blocking=True,
        )
    assert caught.value.translation_key == "command_failed"
    getattr(mock_client, method).assert_awaited_once()

    getattr(mock_client, method).side_effect = None
    await hass.services.async_call(
        domain, service, {ATTR_ENTITY_ID: _entity_id(hass, platform, key), **data}, blocking=True
    )
    await _unload(hass, mock_config_entry)


async def test_switch_states(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """The switches follow the processor; the screensaver remembers what was set."""
    await _setup(hass, mock_config_entry)
    screensaver = _entity_id(hass, Platform.SWITCH, "screensaver")
    # The unit cannot report it, so it is unknown until Home Assistant sets it.
    assert hass.states.get(screensaver).state == STATE_UNKNOWN
    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: screensaver}, blocking=True
    )
    assert hass.states.get(screensaver).state == STATE_ON
    mock_client.set_screensaver.assert_awaited_with(True)

    mock_client.get_muted.return_value = True
    mock_client.get_monitor_muted.return_value = True
    await mock_config_entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(_entity_id(hass, Platform.SWITCH, "mute")).state == STATE_ON
    assert hass.states.get(_entity_id(hass, Platform.SWITCH, "monitor_mute")).state == STATE_ON
    await _unload(hass, mock_config_entry)


async def test_power_switch_keeps_player_available(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """With a mains power switch, an unreachable processor can be switched on and off."""
    turn_on = async_mock_service(hass, "input_boolean", SERVICE_TURN_ON)
    turn_off = async_mock_service(hass, "input_boolean", SERVICE_TURN_OFF)
    offline = Ap2xConnectionError("no route to host")
    mock_client.get_fader.side_effect = offline
    await _setup(
        hass,
        mock_config_entry,
        options={
            CONF_POWER_SWITCH: POWER_SWITCH,
            CONF_POWER_ON_MACRO: "FORMAT_1",
            CONF_POWER_OFF_MACRO: "HDMI 1",
        },
    )
    player = _entity_id(hass, Platform.MEDIA_PLAYER, "media_player")
    assert hass.states.get(player).state == STATE_OFF

    # The unit is still starting up after the mains come on: that is not an error.
    mock_client.set_power.side_effect = offline
    mock_client.run_macro.side_effect = offline
    await hass.services.async_call(
        MEDIA_PLAYER_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: player}, blocking=True
    )
    assert [call.data[ATTR_ENTITY_ID] for call in turn_on] == [POWER_SWITCH]

    await hass.services.async_call(
        MEDIA_PLAYER_DOMAIN, SERVICE_TURN_OFF, {ATTR_ENTITY_ID: player}, blocking=True
    )
    assert [call.data[ATTR_ENTITY_ID] for call in turn_off] == [POWER_SWITCH]
    await _unload(hass, mock_config_entry)


async def test_power_switch_of_wrong_domain_is_refused(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """A power switch outside the allowed domains is never called."""
    await _setup(hass, mock_config_entry, options={CONF_POWER_SWITCH: "script.rack_power"})
    player = _entity_id(hass, Platform.MEDIA_PLAYER, "media_player")
    with pytest.raises(ServiceValidationError) as caught:
        await hass.services.async_call(
            MEDIA_PLAYER_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: player}, blocking=True
        )
    assert caught.value.translation_key == "invalid_power_switch"
    mock_client.set_power.assert_not_awaited()
    await _unload(hass, mock_config_entry)


async def test_volume_in_db(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """Firmware with @VOLUME gets a dB control next to the fader."""
    capabilities = make_capabilities()
    capabilities.volume_db = True
    mock_client.get_volume_db.return_value = 200
    with patch(
        "custom_components.datasat_ap2x.probe_capabilities",
        new=AsyncMock(return_value=capabilities),
    ):
        await _setup(hass, mock_config_entry)
    volume = _entity_id(hass, Platform.NUMBER, "volume_db")
    state = hass.states.get(volume)
    assert float(state.state) == -20.0
    assert state.attributes[ATTR_FRIENDLY_NAME] == f"{TITLE} Master volume"

    await hass.services.async_call(
        NUMBER_DOMAIN, SERVICE_SET_VALUE, {ATTR_ENTITY_ID: volume, ATTR_VALUE: -12.5}, blocking=True
    )
    mock_client.set_volume_db.assert_awaited_once_with(125)

    fader = _entity_id(hass, Platform.NUMBER, "fader")
    assert float(hass.states.get(fader).state) == 7.0
    await hass.services.async_call(
        NUMBER_DOMAIN, SERVICE_SET_VALUE, {ATTR_ENTITY_ID: fader, ATTR_VALUE: 5.5}, blocking=True
    )
    mock_client.set_fader.assert_awaited_once_with(55)
    player = hass.states.get(_entity_id(hass, Platform.MEDIA_PLAYER, "media_player"))
    assert player.attributes["volume_db"] == -20.0
    await _unload(hass, mock_config_entry)


async def test_sensor_for_missing_board_is_removed(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """A supply sensor an earlier version made for a board that is not fitted goes away."""
    mock_config_entry.add_to_hass(hass)
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        Platform.BINARY_SENSOR, DOMAIN, f"{MAC}_volts_h338", config_entry=mock_config_entry
    )
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert registry.async_get(old.entity_id) is None
    assert registry.async_get_entity_id(Platform.BINARY_SENSOR, DOMAIN, f"{MAC}_volts_h336")
    await _unload(hass, mock_config_entry)


async def test_all_boards_while_processor_is_off(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """Before the unit has answered, it is unknown which boards are fitted: all get a sensor."""
    offline = Ap2xConnectionError("no route to host")
    mock_client.get_system_info.side_effect = offline
    mock_client.get_fader.side_effect = offline
    await _setup(hass, mock_config_entry)
    registry = er.async_get(hass)
    assert registry.async_get_entity_id(Platform.BINARY_SENSOR, DOMAIN, f"{MAC}_volts_h338")
    await _unload(hass, mock_config_entry)


async def test_unknown_values_disable_their_controls(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """A value the processor does not report is never shown as a default or sent from."""
    capabilities = make_capabilities()
    capabilities.volume_db = True
    mock_client.get_volume_db.return_value = 200
    with patch(
        "custom_components.datasat_ap2x.probe_capabilities",
        new=AsyncMock(return_value=capabilities),
    ):
        await _setup(hass, mock_config_entry)
    player = _entity_id(hass, Platform.MEDIA_PLAYER, "media_player")
    controls = [
        _entity_id(hass, Platform.NUMBER, "fader"),
        _entity_id(hass, Platform.NUMBER, "volume_db"),
        _entity_id(hass, Platform.NUMBER, "monitor_level"),
        _entity_id(hass, Platform.SWITCH, "mute"),
        _entity_id(hass, Platform.SWITCH, "monitor_mute"),
    ]
    volume_features = (
        MediaPlayerEntityFeature.VOLUME_SET
        | MediaPlayerEntityFeature.VOLUME_STEP
        | MediaPlayerEntityFeature.VOLUME_MUTE
    )
    features = hass.states.get(player).attributes[ATTR_SUPPORTED_FEATURES]
    assert features & volume_features == volume_features

    # The unit answers, but does not report these values.
    for getter in (
        "get_fader",
        "get_volume_db",
        "get_muted",
        "get_monitor_level",
        "get_monitor_muted",
    ):
        getattr(mock_client, getter).return_value = None
    coordinator = mock_config_entry.runtime_data.coordinator
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    for entity_id in controls:
        assert hass.states.get(entity_id).state == STATE_UNAVAILABLE, entity_id
    state = hass.states.get(player)
    assert state.state == STATE_ON
    assert state.attributes[ATTR_SUPPORTED_FEATURES] & volume_features == 0

    # Reported again: the controls come back.
    mock_client.get_fader.return_value = 70
    mock_client.get_volume_db.return_value = 200
    mock_client.get_muted.return_value = False
    mock_client.get_monitor_level.return_value = 70
    mock_client.get_monitor_muted.return_value = False
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    for entity_id in controls:
        assert hass.states.get(entity_id).state != STATE_UNAVAILABLE, entity_id
    features = hass.states.get(player).attributes[ATTR_SUPPORTED_FEATURES]
    assert features & volume_features == volume_features
    await _unload(hass, mock_config_entry)
