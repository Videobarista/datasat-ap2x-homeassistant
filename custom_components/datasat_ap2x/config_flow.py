"""Config flow for the Datasat AP20/AP25 integration."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.device_registry import format_mac
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo

from .api import (
    DEFAULT_PORT,
    Ap2xAuthError,
    Ap2xClient,
    Ap2xConnectionError,
    Ap2xProtocolError,
    Ap2xSystemInfo,
    is_safe_argument,
    is_safe_password,
)
from .const import (
    CONF_ENABLE_PULSE,
    CONF_FORMATS,
    CONF_MAC,
    CONF_MACROS,
    CONF_POWER_OFF_MACRO,
    CONF_POWER_ON_MACRO,
    CONF_POWER_SWITCH,
    CONF_SCAN_INTERVAL,
    CONF_SERIAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
    POWER_SWITCH_DOMAINS,
)

_LOGGER = logging.getLogger(__name__)

USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): selector.TextSelector(
            selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
        ),
        vol.Required(CONF_PORT, default=DEFAULT_PORT): selector.NumberSelector(
            selector.NumberSelectorConfig(min=1, max=65535, mode=selector.NumberSelectorMode.BOX)
        ),
        vol.Optional(CONF_PASSWORD, default=""): selector.TextSelector(
            selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
        ),
    }
)

PASSWORD_SCHEMA = vol.Schema(
    {
        vol.Optional(CONF_PASSWORD, default=""): selector.TextSelector(
            selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
        ),
    }
)

RECONFIGURE_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): selector.TextSelector(
            selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
        ),
        vol.Required(CONF_PORT, default=DEFAULT_PORT): selector.NumberSelector(
            selector.NumberSelectorConfig(min=1, max=65535, mode=selector.NumberSelectorMode.BOX)
        ),
        vol.Optional(CONF_PASSWORD): selector.TextSelector(
            selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
        ),
    }
)

# Option fields that hold names sent to the processor, and whether they hold a list.
_NAME_FIELDS = {
    CONF_FORMATS: True,
    CONF_MACROS: True,
    CONF_POWER_ON_MACRO: False,
    CONF_POWER_OFF_MACRO: False,
}


def _normalized_mac(mac: str | None) -> str:
    """Return a MAC address as 12 upper-case hex digits, whatever its notation."""
    return format_mac(mac or "").replace(":", "").upper()


def _unique_id(system: Ap2xSystemInfo, host: str, port: int) -> str:
    """Return the unique id of a processor: its MAC, else its serial, else its address."""
    return system.mac or system.serial or f"{host}:{port}"


def _default_title(host: str) -> str:
    """Return the title a processor gets when it is added."""
    return f"Datasat AP20/AP25 ({host})"


async def _async_identify(
    host: str, port: int, password: str
) -> tuple[Ap2xSystemInfo | None, dict[str, str]]:
    """Connect to a processor and read its identification.

    Returns the identification, or None with an error per form field.
    """
    if password and not is_safe_password(password):
        return None, {CONF_PASSWORD: "invalid_password"}

    client = Ap2xClient(host, port, password or None)
    try:
        await client.connect()
        return await client.get_system_info(), {}
    except Ap2xAuthError:
        return None, {"base": "invalid_auth"}
    except Ap2xConnectionError as err:
        _LOGGER.debug("Connection test to %s:%s failed: %s", host, port, err)
        return None, {"base": "cannot_connect"}
    except Ap2xProtocolError as err:
        _LOGGER.debug("Unexpected answer from %s:%s: %s", host, port, err)
        return None, {"base": "not_a_processor"}
    except Exception:
        _LOGGER.exception("Unexpected error while testing %s:%s", host, port)
        return None, {"base": "unknown"}
    finally:
        await client.disconnect()


def _entry_data(host: str, port: int, password: str, system: Ap2xSystemInfo) -> dict[str, Any]:
    """Return the config entry data for a processor that answered."""
    return {
        CONF_HOST: host,
        CONF_PORT: port,
        CONF_PASSWORD: password,
        CONF_MAC: system.mac,
        CONF_SERIAL: system.serial,
    }


class Ap2xConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add a processor by hand or from DHCP discovery; re-authenticate; reconfigure."""

    VERSION = 1

    def __init__(self) -> None:
        """Start without a discovered processor."""
        self._discovered_host: str | None = None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for connection details and verify them against the processor."""
        errors: dict[str, str] = {}

        if user_input is not None:
            host = str(user_input[CONF_HOST]).strip()
            port = int(user_input[CONF_PORT])
            password = str(user_input.get(CONF_PASSWORD) or "")
            system, errors = await _async_identify(host, port, password)
            if system is not None:
                await self.async_set_unique_id(_unique_id(system, host, port))
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=_default_title(host), data=_entry_data(host, port, password, system)
                )

        return self.async_show_form(step_id="user", data_schema=USER_SCHEMA, errors=errors)

    async def async_step_dhcp(self, discovery_info: DhcpServiceInfo) -> ConfigFlowResult:
        """Handle a processor that Home Assistant saw on the network.

        Home Assistant matches the MAC address block Datasat registered with the
        IEEE (00:50:C2:B2:D). A processor that is already set up only gets its
        new address, so it keeps working after its IP address changes.
        """
        mac = _normalized_mac(discovery_info.macaddress)
        host = discovery_info.ip
        for entry in self._async_current_entries(include_ignore=False):
            if mac in (_normalized_mac(entry.unique_id), _normalized_mac(entry.data.get(CONF_MAC))):
                if entry.data.get(CONF_HOST) == host:
                    return self.async_abort(reason="already_configured")
                _LOGGER.debug("Processor %s moved to %s", entry.title, host)
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_HOST: host}, reason="already_configured"
                )

        await self.async_set_unique_id(mac)
        self._abort_if_unique_id_configured()
        self._discovered_host = host
        self.context["title_placeholders"] = {"host": host}
        return await self.async_step_discovery_confirm()

    async def async_step_discovery_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the password, if any, of a discovered processor and add it."""
        host = self._discovered_host or ""
        errors: dict[str, str] = {}
        if user_input is not None:
            password = str(user_input.get(CONF_PASSWORD) or "")
            system, errors = await _async_identify(host, DEFAULT_PORT, password)
            if system is not None:
                await self.async_set_unique_id(
                    _unique_id(system, host, DEFAULT_PORT), raise_on_progress=False
                )
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=_default_title(host),
                    data=_entry_data(host, DEFAULT_PORT, password, system),
                )

        return self.async_show_form(
            step_id="discovery_confirm",
            data_schema=PASSWORD_SCHEMA,
            description_placeholders={"host": host},
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Start re-authentication after the processor refused the password."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the new password and check it against the processor."""
        entry = self._get_reauth_entry()
        host = entry.data[CONF_HOST]
        port = entry.data[CONF_PORT]
        errors: dict[str, str] = {}
        if user_input is not None:
            password = str(user_input.get(CONF_PASSWORD) or "")
            system, errors = await _async_identify(host, port, password)
            if system is not None:
                await self.async_set_unique_id(_unique_id(system, host, port))
                self._abort_if_unique_id_mismatch(reason="wrong_device")
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_PASSWORD: password}
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=PASSWORD_SCHEMA,
            description_placeholders={"title": entry.title},
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the address, port or password of a processor that is set up.

        The processor that answers must be the same unit, so a typo cannot
        silently point the entry at another processor.
        """
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            host = str(user_input[CONF_HOST]).strip()
            port = int(user_input[CONF_PORT])
            password = str(user_input.get(CONF_PASSWORD) or "") or entry.data.get(CONF_PASSWORD, "")
            system, errors = await _async_identify(host, port, password)
            if system is not None:
                await self.async_set_unique_id(_unique_id(system, host, port))
                self._abort_if_unique_id_mismatch(reason="wrong_device")
                title = entry.title
                if title == _default_title(entry.data[CONF_HOST]):
                    title = _default_title(host)
                return self.async_update_reload_and_abort(
                    entry, title=title, data_updates=_entry_data(host, port, password, system)
                )

        values = user_input or entry.data
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                RECONFIGURE_SCHEMA,
                {CONF_HOST: values.get(CONF_HOST), CONF_PORT: values.get(CONF_PORT)},
            ),
            description_placeholders={"title": entry.title},
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> Ap2xOptionsFlow:
        """Return the options flow."""
        return Ap2xOptionsFlow()


def _invalid_name_fields(values: dict[str, Any]) -> dict[str, str]:
    """Return an error per option field that holds a name the processor cannot take."""
    errors: dict[str, str] = {}
    for key, is_list in _NAME_FIELDS.items():
        text = str(values.get(key) or "").strip()
        if not text:
            continue
        names = [name.strip() for name in text.split(",")] if is_list else [text]
        if any(name and not is_safe_argument(name) for name in names):
            errors[key] = "invalid_names"
    return errors


def _options_schema(values: dict[str, Any]) -> vol.Schema:
    """Build the options form, prefilled with values."""
    return vol.Schema(
        {
            vol.Optional(
                CONF_FORMATS, description={"suggested_value": values.get(CONF_FORMATS)}
            ): selector.TextSelector(),
            vol.Optional(
                CONF_MACROS, description={"suggested_value": values.get(CONF_MACROS)}
            ): selector.TextSelector(),
            vol.Optional(
                CONF_POWER_SWITCH, description={"suggested_value": values.get(CONF_POWER_SWITCH)}
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain=list(POWER_SWITCH_DOMAINS))
            ),
            vol.Optional(
                CONF_POWER_ON_MACRO,
                description={"suggested_value": values.get(CONF_POWER_ON_MACRO)},
            ): selector.TextSelector(),
            vol.Optional(
                CONF_POWER_OFF_MACRO,
                description={"suggested_value": values.get(CONF_POWER_OFF_MACRO)},
            ): selector.TextSelector(),
            vol.Optional(
                CONF_ENABLE_PULSE, default=bool(values.get(CONF_ENABLE_PULSE, False))
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_SCAN_INTERVAL,
                default=values.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=MIN_SCAN_INTERVAL,
                    max=MAX_SCAN_INTERVAL,
                    mode=selector.NumberSelectorMode.BOX,
                    unit_of_measurement="s",
                )
            ),
        }
    )


class Ap2xOptionsFlow(OptionsFlow):
    """Options: formats, macros, power control, GPIO pulses and poll interval."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show, check and store the options."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _invalid_name_fields(user_input)
            if not errors:
                cleaned = {
                    key: value for key, value in user_input.items() if value not in ("", None)
                }
                return self.async_create_entry(title="", data=cleaned)

        values = user_input if user_input is not None else dict(self.config_entry.options)
        return self.async_show_form(
            step_id="init", data_schema=_options_schema(values), errors=errors
        )
