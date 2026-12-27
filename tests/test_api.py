"""Tests for the TCP client, against a scripted processor that can misbehave."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
import logging

import pytest

from custom_components.datasat_ap2x.api import (
    AUTH_LEVEL_SETUP,
    LINE_LIMIT,
    MAX_ARGUMENT_LENGTH,
    MAX_NAMES,
    Ap2xAuthError,
    Ap2xClient,
    Ap2xConnectionError,
    Ap2xInvalidArgument,
    Ap2xProtocolError,
    _reason,
    is_safe_argument,
    is_safe_password,
    parse_name_list,
    probe_capabilities,
)

from .fake_ap20 import HOST, MAC, SERIAL, FakeAP20, connected_to


@contextmanager
def captured_log() -> Iterator[list[logging.LogRecord]]:
    """Capture everything the client logs, including debug lines."""
    records: list[logging.LogRecord] = []
    handler = logging.Handler()
    handler.emit = records.append  # type: ignore[method-assign]
    logger = logging.getLogger("custom_components.datasat_ap2x.api")
    previous = logger.level
    logger.setLevel(logging.DEBUG)
    logger.addHandler(handler)
    try:
        yield records
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous)


def _text(records: list[logging.LogRecord]) -> str:
    return "\n".join(record.getMessage() for record in records)


# ---- Input checks ---------------------------------------------------------


@pytest.mark.parametrize(
    "name", ["DCP 5.1 discrete", "HDMI 1", "Mic via center", "8CH 7.1", "x" * MAX_ARGUMENT_LENGTH]
)
def test_safe_names(name: str) -> None:
    """Real format and macro names pass."""
    assert is_safe_argument(name)


@pytest.mark.parametrize(
    "name",
    [
        "",
        "Nonsync\r@POWER 0",
        "line\nbreak",
        "tab\there",
        "nul\x00",
        "Kanaal é",
        "mail@example",
        "x" * (MAX_ARGUMENT_LENGTH + 1),
    ],
)
def test_unsafe_names(name: str) -> None:
    """Names that could end a command line, or that the unit cannot hold, are refused."""
    assert not is_safe_argument(name)


def test_passwords() -> None:
    """Passwords may contain '@' but never characters that end the line."""
    assert is_safe_password("p@ss word!")
    assert not is_safe_password("pw\r@POWER 0")
    assert not is_safe_password("")


def test_parse_name_list_caps_and_cleans() -> None:
    """Listings are trimmed, deduplicated, cleaned and capped."""
    raw = ",".join(
        [" HDMI 1 ", "HDMI 1", "bad@name", "Kanaal é", ""] + [f"F{i}" for i in range(100)]
    )
    names = parse_name_list(raw)
    assert names[0] == "HDMI 1"
    assert len(names) == MAX_NAMES
    assert len(set(names)) == len(names)
    assert "bad@name" not in names
    assert "Kanaal é" not in names


async def test_format_name_with_carriage_return_is_never_sent() -> None:
    """A second command smuggled into a name is refused before anything is sent."""
    device = FakeAP20()
    client = Ap2xClient(HOST)
    with connected_to(device), pytest.raises(Ap2xInvalidArgument):
        await client.set_format("Nonsync\r@POWER 0")
    assert device.sent == []


async def test_macro_name_with_carriage_return_is_never_sent() -> None:
    """The same check guards macro names."""
    device = FakeAP20()
    client = Ap2xClient(HOST)
    with connected_to(device), pytest.raises(Ap2xInvalidArgument):
        await client.run_macro("FORMAT_1\r@POWER 0")
    assert device.sent == []


async def test_command_with_control_characters_is_refused() -> None:
    """The client itself refuses any command line with control characters."""
    device = FakeAP20()
    client = Ap2xClient(HOST)
    with connected_to(device), pytest.raises(Ap2xInvalidArgument):
        await client.command("FADER 70\r@POWER 0")
    assert device.sent == []


async def test_unsafe_password_is_never_sent() -> None:
    """A password with control characters is refused without connecting."""
    device = FakeAP20()
    client = Ap2xClient(HOST, password="pw\r@POWER 0")
    with connected_to(device), pytest.raises(Ap2xAuthError):
        await client.get_fader()
    assert device.sent == []
    assert device.connections == 0


async def test_pulse_out_of_range_is_refused() -> None:
    """GPIO numbers outside 1-21 never reach the unit."""
    device = FakeAP20()
    client = Ap2xClient(HOST)
    with connected_to(device), pytest.raises(Ap2xInvalidArgument):
        await client.pulse_gpio(22)
    assert device.sent == []


# ---- Authentication -------------------------------------------------------


async def test_auth_level_recorded_and_password_not_logged() -> None:
    """The login level is recorded and the password never appears in the log."""
    device = FakeAP20(AUTH="AUTH SETUP")
    client = Ap2xClient(HOST, password="s3cret-pw")
    with connected_to(device), captured_log() as records:
        assert await client.get_fader() == 70
    assert client.auth_level == AUTH_LEVEL_SETUP
    assert device.sent[0] == "@AUTH s3cret-pw"
    assert "s3cret-pw" not in _text(records)
    assert "AUTH ***" in _text(records)


async def test_rejected_password() -> None:
    """SECERR on login is an authentication error and closes the socket."""
    device = FakeAP20(AUTH="AUTH SECERR")
    client = Ap2xClient(HOST, password="wrong")
    with connected_to(device), pytest.raises(Ap2xAuthError):
        await client.get_fader()
    assert not client.connected


async def test_secerr_on_a_command_is_an_auth_error() -> None:
    """A command refused for lack of a password raises an authentication error."""
    device = FakeAP20(FADER="SECERR")
    client = Ap2xClient(HOST)
    with connected_to(device), pytest.raises(Ap2xAuthError):
        await client.get_fader()


# ---- Untrusted replies ----------------------------------------------------


async def test_overlong_reply_resets_the_connection() -> None:
    """A reply without terminator beyond the limit is a protocol error, not a hang."""
    device = FakeAP20(FADER=b"A" * (LINE_LIMIT + 100))
    client = Ap2xClient(HOST)
    with connected_to(device):
        with pytest.raises(Ap2xProtocolError):
            await client.get_fader()
        assert not client.connected

        device.replies["FADER"] = "FADER 70"
        assert await client.get_fader() == 70
    assert device.connections == 2


async def test_unexpected_extra_line_resynchronises() -> None:
    """An extra reply is caught at the next command and the connection starts afresh."""
    device = FakeAP20(FADER="FADER 70\rPOWER 1")
    client = Ap2xClient(HOST)
    with connected_to(device):
        assert await client.get_fader() == 70
        with pytest.raises(Ap2xProtocolError):
            await client.get_monitor_level()
        assert not client.connected
        assert await client.get_monitor_level() == 100


async def test_write_reply_must_belong_to_the_command() -> None:
    """A write command whose reply belongs to something else is a protocol error."""
    device = FakeAP20(RUNMACRO="FADER 70")
    client = Ap2xClient(HOST)
    with connected_to(device), pytest.raises(Ap2xProtocolError):
        await client.run_macro("FORMAT_1")


async def test_refused_macro_returns_false() -> None:
    """ERR from the unit means the macro does not exist."""
    device = FakeAP20(RUNMACRO="ERR no macro")
    client = Ap2xClient(HOST)
    with connected_to(device):
        assert await client.run_macro("FORMAT_9") is False


@pytest.mark.parametrize(
    ("reply", "expected"),
    [("FADER 999", None), ("FADER -5", None), ("FADER abc", None), ("FADER 35", 35)],
)
async def test_fader_out_of_range_is_ignored(reply: str, expected: int | None) -> None:
    """Values outside the documented range are treated as unknown."""
    device = FakeAP20(FADER=reply)
    client = Ap2xClient(HOST)
    with connected_to(device):
        assert await client.get_fader() == expected


async def test_non_finite_numbers_keep_their_position() -> None:
    """'inf', 'nan' and text become None without shifting the fields after them."""
    device = FakeAP20(
        HEALTH=lambda cmd: (
            "HEALTH TEMPERATURE 34,inf,nan"
            if cmd == "HEALTH TEMPERATURE"
            else "HEALTH H336VOLTS inf,3.39,5.10,15.0,-15.0-,0.0,1"
        )
    )
    client = Ap2xClient(HOST)
    with connected_to(device):
        assert await client.get_temperatures() == [34.0, None, None]
        volts = await client.get_volts("H336")
    assert volts.ok is None
    assert volts.values == [3.39, 5.10, 15.0, None, 0.0, 1.0]


async def test_identification_is_cleaned_and_kept_out_of_the_log() -> None:
    """Identification is parsed, while MAC, serial and site names stay out of the log."""
    device = FakeAP20()
    client = Ap2xClient(HOST)
    with connected_to(device), captured_log() as records:
        info = await client.get_system_info()
    assert info.version == "3.1.2"
    assert info.mac == MAC
    assert info.serial == SERIAL
    assert info.theater == "Theater-3"
    assert info.boards == ["H331", "H332", "HDMI"]
    log = _text(records)
    for private in (MAC, SERIAL, "Circuit-1", "Theater-3"):
        assert private not in log
    # The configured address is logged on connect; the one inside @IDENTIFY is not.
    assert f"AP20 {HOST}" not in log


async def test_probe_on_an_ap20() -> None:
    """The probe finds what a real AP20 supports, and nothing it does not."""
    device = FakeAP20()
    client = Ap2xClient(HOST)
    with connected_to(device):
        caps = await probe_capabilities(client)
    assert caps.power
    assert caps.pulse
    assert caps.screensaver
    assert not caps.volume_db
    assert caps.names_command == "FORMATNAMES"
    assert caps.format_names == ["DCP 5.1 discrete", "HDMI 1 Stereo", "Nonsync"]
    assert caps.macro_names == ["FORMAT_1", "HDMI 1"]


async def test_probe_ignores_a_reply_for_another_command() -> None:
    """A POWER probe answered with something else does not enable power control."""
    device = FakeAP20(POWER="FADER 70")
    client = Ap2xClient(HOST)
    with connected_to(device):
        caps = await probe_capabilities(client)
    assert not caps.power
    assert not caps.pulse


async def test_timeout_names_the_reason() -> None:
    """A processor that stays silent gives a readable reason, not an empty one."""
    device = FakeAP20(POWER=None)
    client = Ap2xClient(HOST)
    with connected_to(device), pytest.raises(Ap2xConnectionError) as caught:
        await client.command("POWER", timeout=0.01)
    assert str(caught.value) == f"I/O error while sending 'POWER' to {HOST}: no reply in time"
    assert not client.connected


@pytest.mark.parametrize(
    ("err", "expected"),
    [
        (TimeoutError(), "no reply in time"),
        (asyncio.IncompleteReadError(b"", None), "the processor closed the connection"),
        (
            ConnectionResetError(104, "Connection reset by peer"),
            "[Errno 104] Connection reset by peer",
        ),
        (ConnectionRefusedError(), "ConnectionRefusedError"),
    ],
)
def test_reason_is_never_empty(err: BaseException, expected: str) -> None:
    """Every network error is described, also when it carries no message."""
    assert _reason(err) == expected


# ---- Connecting, logging in and odd replies --------------------------------


@pytest.fixture
def short_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the client give up quickly on a silent processor."""
    monkeypatch.setattr("custom_components.datasat_ap2x.api._TIMEOUT", 0.01)


@pytest.mark.parametrize(
    ("reply", "level"),
    [("AUTH OP", "OP"), ("AUTH SETUP", AUTH_LEVEL_SETUP), ("AUTH WELCOME", None)],
)
async def test_login_levels(reply: str, level: str | None) -> None:
    """The reply to AUTH tells which password was used; an unknown reply is no level."""
    device = FakeAP20(AUTH=reply)
    client = Ap2xClient(HOST, 14500, "netcmd")
    with connected_to(device):
        await client.connect()
        await client.connect()  # already connected: nothing happens
    assert client.auth_level == level
    assert device.sent == ["@AUTH netcmd"]
    await client.disconnect()


async def test_login_refused() -> None:
    """SECERR closes the connection and reports a refused password."""
    client = Ap2xClient(HOST, 14500, "wrong")
    with connected_to(FakeAP20(AUTH="SECERR")), pytest.raises(Ap2xAuthError):
        await client.connect()
    assert not client.connected


async def test_login_unanswered(short_timeout: None) -> None:
    """A processor that does not answer AUTH is treated as unreachable."""
    client = Ap2xClient(HOST, 14500, "netcmd")
    with connected_to(FakeAP20(AUTH=None)), pytest.raises(Ap2xConnectionError) as caught:
        await client.connect()
    assert "Authentication" in str(caught.value)
    assert not client.connected


async def test_connection_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """A refused TCP connection is reported with its reason."""

    async def refuse(*args: object, **kwargs: object) -> None:
        raise ConnectionRefusedError(111, "Connection refused")

    monkeypatch.setattr("custom_components.datasat_ap2x.api.asyncio.open_connection", refuse)
    client = Ap2xClient(HOST)
    with pytest.raises(Ap2xConnectionError, match="Connection refused"):
        await client.connect()


async def test_close_error_is_only_logged() -> None:
    """An error while closing the socket does not reach the caller."""
    device = FakeAP20()
    client = Ap2xClient(HOST)
    with connected_to(device):
        await client.connect()

    async def broken() -> None:
        raise OSError("already gone")

    client._writer.wait_closed = broken  # type: ignore[union-attr]
    with captured_log() as records:
        await client.disconnect()
        await client.disconnect()  # nothing left to close
    assert "already gone" in _text(records)


async def test_unsupported_probe_command_times_out(short_timeout: None) -> None:
    """A command the unit ignores counts as unsupported."""
    client = Ap2xClient(HOST)
    with connected_to(FakeAP20(VOLUME=None)):
        assert await client.try_command("VOLUME", timeout=0.01) is None
    await client.disconnect()


async def test_system_info_without_mac_in_system_reply() -> None:
    """Firmware that leaves the MAC out of @SYSTEM is asked with @MAC."""
    device = FakeAP20(SYSTEM="VER 3.0.0\nnonsense", MAC=f"MAC {MAC}")
    client = Ap2xClient(HOST)
    with connected_to(device):
        info = await client.get_system_info()
    assert info.mac == MAC
    assert "@MAC" in device.sent
    await client.disconnect()


async def test_setters_and_refusals() -> None:
    """Writes are clamped to their range; refusals are logged as warnings, not raised."""
    device = FakeAP20(
        MONITORLEVEL="MONITORLEVEL 100",
        VOLUME="ERR",
        SCR="OK",
        RUNMACRO="ERR unknown macro",
        PULSE="ERR",
    )
    client = Ap2xClient(HOST)
    with connected_to(device), captured_log() as records:
        await client.set_monitor_level(250)
        await client.set_volume_db(-5)
        await client.set_screensaver(True)
        assert await client.run_macro("FORMAT_1") is False
        assert await client.pulse_gpio(3) is False
    assert "@MONITORLEVEL 100" in device.sent
    assert "@VOLUME 0" in device.sent
    assert "@SCR OFF" in device.sent
    text = _text(records)
    assert "refused 'VOLUME 0'" in text
    assert "was not executed" in text
    assert "was not accepted" in text
    await client.disconnect()


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ("HEALTH H336VOLTS NA", (False, None, [])),
        ("HEALTH H336VOLTS x,y", (True, None, [None])),
        ("HEALTH H336VOLTS 0,3.3,5.0", (True, False, [3.3, 5.0])),
        ("HEALTH H336VOLTS 7,3.3", (True, None, [3.3])),
    ],
)
async def test_voltage_records(reply: str, expected: tuple) -> None:
    """Missing boards, unreadable records and fault flags are told apart."""
    client = Ap2xClient(HOST)
    with connected_to(FakeAP20(HEALTH=reply)):
        record = await client.get_volts("H336")
    assert (record.present, record.ok, record.values) == expected
    await client.disconnect()


async def test_odd_numbers_are_unknown() -> None:
    """Values that are not numbers, or out of range, read as unknown."""
    client = Ap2xClient(HOST)
    with connected_to(FakeAP20(FADER="FADER loud", MUTED="MUTED 7", MONITORLEVEL="MONITORLEVEL")):
        assert await client.get_fader() is None
        assert await client.get_muted() is None
        assert await client.get_monitor_level() is None
    await client.disconnect()
