"""Tests for the Datasat AP20/AP25 config and options flows."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.datasat_ap2x.api import Ap2xAuthError, Ap2xConnectionError, Ap2xProtocolError
from custom_components.datasat_ap2x.const import (
    CONF_ENABLE_PULSE,
    CONF_FORMATS,
    CONF_MAC,
    CONF_MACROS,
    CONF_POWER_ON_MACRO,
    CONF_SCAN_INTERVAL,
    CONF_SERIAL,
    DOMAIN,
)
from homeassistant.config_entries import SOURCE_DHCP, SOURCE_USER
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo

from .conftest import HOST, MAC, PORT, SERIAL, TITLE, make_system_info

pytestmark = pytest.mark.usefixtures("mock_setup_entry")

USER_INPUT = {CONF_HOST: HOST, CONF_PORT: PORT, CONF_PASSWORD: ""}

NEW_HOST = "192.0.2.21"
# A MAC address in the block Datasat registered with the IEEE, as DHCP reports it.
DISCOVERED_MAC = "0050c2b2d0ab"
DHCP_INFO = DhcpServiceInfo(ip=NEW_HOST, hostname="ap20", macaddress=DISCOVERED_MAC)


async def test_user_flow(hass: HomeAssistant, mock_client: MagicMock) -> None:
    """A manual setup tests the connection and creates an entry keyed by MAC address."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, CONF_HOST: f" {HOST} "}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == TITLE
    assert result["data"] == {
        CONF_HOST: HOST,
        CONF_PORT: PORT,
        CONF_PASSWORD: "",
        CONF_MAC: MAC,
        CONF_SERIAL: SERIAL,
    }
    assert result["result"].unique_id == MAC
    mock_client.connect.assert_awaited_once()
    mock_client.disconnect.assert_awaited()


@pytest.mark.parametrize(
    ("side_effect", "error"),
    [
        (Ap2xAuthError("SECERR"), "invalid_auth"),
        (Ap2xConnectionError("refused"), "cannot_connect"),
        (Ap2xProtocolError("not a Datasat"), "not_a_processor"),
        (RuntimeError("boom"), "unknown"),
    ],
)
async def test_user_flow_errors(
    hass: HomeAssistant,
    mock_client: MagicMock,
    side_effect: Exception,
    error: str,
) -> None:
    """Errors are shown on the form, the socket is closed, and the flow recovers."""
    mock_client.connect.side_effect = side_effect
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}
    mock_client.disconnect.assert_awaited()

    mock_client.connect.side_effect = None
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.parametrize(
    ("mac", "serial", "unique_id"),
    [
        (None, SERIAL, SERIAL),
        (None, None, f"{HOST}:{PORT}"),
    ],
)
async def test_user_flow_unique_id_fallback(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mac: str | None,
    serial: str | None,
    unique_id: str,
) -> None:
    """Without a MAC address the serial number, then host and port, identify the unit."""
    mock_client.get_system_info.return_value = make_system_info(mac=mac, serial=serial)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == unique_id


async def test_user_flow_already_configured(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Adding the same processor twice is refused."""
    mock_config_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_user_flow_unsafe_password(hass: HomeAssistant, mock_client: MagicMock) -> None:
    """A password with control characters is refused before anything is sent."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, CONF_PASSWORD: "pw\r@POWER 0"}
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_PASSWORD: "invalid_password"}
    mock_client.connect.assert_not_awaited()

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, CONF_PASSWORD: "p@ssword"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_PASSWORD] == "p@ssword"


async def test_options_flow(hass: HomeAssistant, mock_config_entry: MockConfigEntry) -> None:
    """Options are stored, fields left empty are not, and pulses stay off by default."""
    mock_config_entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_FORMATS: "DCP 5.1 discrete, Nonsync",
            CONF_MACROS: "",
            CONF_POWER_ON_MACRO: "FORMAT_1",
            CONF_SCAN_INTERVAL: 20,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_config_entry.options == {
        CONF_FORMATS: "DCP 5.1 discrete, Nonsync",
        CONF_POWER_ON_MACRO: "FORMAT_1",
        CONF_ENABLE_PULSE: False,
        CONF_SCAN_INTERVAL: 20,
    }


@pytest.mark.parametrize(
    ("field", "value"),
    [
        (CONF_FORMATS, "Nonsync, HDMI 1\r@POWER 0"),
        (CONF_MACROS, "FORMAT_1, bad@macro"),
        (CONF_POWER_ON_MACRO, "Kanaal \u00e9"),
    ],
)
async def test_options_flow_unsafe_names(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, field: str, value: str
) -> None:
    """Names the processor cannot take are refused per field, and nothing is stored."""
    mock_config_entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {field: value})

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {field: "invalid_names"}
    assert mock_config_entry.options == {}

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_ENABLE_PULSE: True}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_config_entry.options[CONF_ENABLE_PULSE] is True


async def test_dhcp_discovery_adds_processor(hass: HomeAssistant, mock_client: MagicMock) -> None:
    """A processor found by DHCP is added after confirming, at the discovered address."""
    mock_client.get_system_info.return_value = make_system_info(mac="0050C2B2D0AB")
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_DHCP}, data=DHCP_INFO
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "discovery_confirm"
    assert result["description_placeholders"] == {"host": NEW_HOST}

    mock_client.get_system_info.side_effect = Ap2xAuthError("SECERR")
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_PASSWORD: ""})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}

    mock_client.get_system_info.side_effect = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "netcmd"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == f"Datasat AP20/AP25 ({NEW_HOST})"
    assert result["data"][CONF_HOST] == NEW_HOST
    assert result["data"][CONF_PORT] == PORT
    assert result["data"][CONF_PASSWORD] == "netcmd"
    assert result["result"].unique_id == "0050C2B2D0AB"


async def test_dhcp_discovery_of_configured_processor(
    hass: HomeAssistant, mock_client: MagicMock
) -> None:
    """A known processor at its known address is not offered again."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="00:50:C2:B2:D0:AB",
        data={**USER_INPUT, CONF_HOST: NEW_HOST, CONF_MAC: "00:50:C2:B2:D0:AB"},
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_DHCP}, data=DHCP_INFO
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    mock_client.connect.assert_not_awaited()


async def test_dhcp_discovery_updates_moved_processor(
    hass: HomeAssistant, mock_client: MagicMock
) -> None:
    """A known processor that got a new IP address is followed to it."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="0050C2B2D0AB",
        title=TITLE,
        data={**USER_INPUT, CONF_MAC: "0050C2B2D0AB"},
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_DHCP}, data=DHCP_INFO
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == NEW_HOST


async def test_dhcp_discovery_ignored_processor(hass: HomeAssistant) -> None:
    """A processor the user chose to ignore is not offered again."""
    MockConfigEntry(domain=DOMAIN, unique_id="0050C2B2D0AB", source="ignore").add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_DHCP}, data=DHCP_INFO
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reauth_flow(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """A new password is checked against the processor and stored."""
    mock_config_entry.add_to_hass(hass)
    result = await mock_config_entry.start_reauth_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"

    mock_client.get_system_info.side_effect = Ap2xAuthError("SECERR")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "wrong"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}

    mock_client.get_system_info.side_effect = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "netcmd"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert mock_config_entry.data[CONF_PASSWORD] == "netcmd"


async def test_reauth_flow_other_processor(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """A different processor at the address is refused during re-authentication."""
    mock_config_entry.add_to_hass(hass)
    mock_client.get_system_info.return_value = make_system_info(mac="0050C2B2D0AB")
    result = await mock_config_entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "netcmd"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_device"
    assert mock_config_entry.data[CONF_PASSWORD] == ""


async def test_reconfigure_flow(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """The address and port can change; the title follows a default title."""
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        mock_config_entry, data={**mock_config_entry.data, CONF_PASSWORD: "netcmd"}
    )
    result = await mock_config_entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"

    mock_client.get_system_info.side_effect = Ap2xConnectionError("refused")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: NEW_HOST, CONF_PORT: 14501}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}

    mock_client.get_system_info.side_effect = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: NEW_HOST, CONF_PORT: 14501}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert mock_config_entry.data[CONF_HOST] == NEW_HOST
    assert mock_config_entry.data[CONF_PORT] == 14501
    # An empty password field keeps the password that was set.
    assert mock_config_entry.data[CONF_PASSWORD] == "netcmd"
    assert mock_config_entry.title == f"Datasat AP20/AP25 ({NEW_HOST})"


async def test_reconfigure_keeps_custom_title(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """A title the user chose stays, and a new password replaces the old one."""
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(mock_config_entry, title="Screen 3")
    result = await mock_config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: NEW_HOST, CONF_PORT: PORT, CONF_PASSWORD: "netcmd"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert mock_config_entry.title == "Screen 3"
    assert mock_config_entry.data[CONF_PASSWORD] == "netcmd"


async def test_reconfigure_other_processor(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """Pointing the entry at a different processor is refused."""
    mock_config_entry.add_to_hass(hass)
    mock_client.get_system_info.return_value = make_system_info(mac="0050C2B2D0AB")
    result = await mock_config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: NEW_HOST, CONF_PORT: PORT}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_device"
    assert mock_config_entry.data[CONF_HOST] == HOST
