# Datasat AP20/AP25 — Home Assistant integration

<!-- ha-marketplace:exclude-start -->
[![Ruff](https://github.com/Videobarista/datasat-ap2x-homeassistant/actions/workflows/ruff.yml/badge.svg?branch=main)](https://github.com/Videobarista/datasat-ap2x-homeassistant/actions/workflows/ruff.yml)
[![hassfest](https://github.com/Videobarista/datasat-ap2x-homeassistant/actions/workflows/hassfest.yml/badge.svg?branch=main)](https://github.com/Videobarista/datasat-ap2x-homeassistant/actions/workflows/hassfest.yml)
[![HACS](https://github.com/Videobarista/datasat-ap2x-homeassistant/actions/workflows/hacs.yml/badge.svg?branch=main)](https://github.com/Videobarista/datasat-ap2x-homeassistant/actions/workflows/hacs.yml)
[![CodeQL](https://github.com/Videobarista/datasat-ap2x-homeassistant/actions/workflows/codeql.yml/badge.svg?branch=main)](https://github.com/Videobarista/datasat-ap2x-homeassistant/actions/workflows/codeql.yml)
[![Tests](https://github.com/Videobarista/datasat-ap2x-homeassistant/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/Videobarista/datasat-ap2x-homeassistant/actions/workflows/tests.yml)
[![Release](https://img.shields.io/github/v/release/Videobarista/datasat-ap2x-homeassistant?display_name=tag)](https://github.com/Videobarista/datasat-ap2x-homeassistant/releases)

[![GitHub stars](https://img.shields.io/github/stars/Videobarista/datasat-ap2x-homeassistant?style=flat&logo=github)](https://github.com/Videobarista/datasat-ap2x-homeassistant/stargazers)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![Local only](https://github.com/Videobarista/datasat-ap2x-homeassistant/actions/workflows/local-only.yml/badge.svg?branch=main)](https://github.com/Videobarista/datasat-ap2x-homeassistant/actions/workflows/local-only.yml)
[![IoT class](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2FVideobarista%2Fdatasat-ap2x-homeassistant%2Fmain%2Fcustom_components%2Fdatasat_ap2x%2Fmanifest.json&query=%24.iot_class&label=IoT%20class&color=41BDF5)](#local-only)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Gold quality scale aligned](https://img.shields.io/badge/Gold-quality%20scale%20aligned-d4af37.svg)](#quality-scale)

[![Open your Home Assistant instance and open this repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Videobarista&repository=datasat-ap2x-homeassistant&category=integration)
<!-- ha-marketplace:exclude-end -->

Custom integration for the Datasat AP20 and AP25 cinema audio processors, using
the TN-H413 rev D remote command API over TCP (port 14500). Fader, mute, format
and power on your dashboard and in automations, next to the projector and the
cinema server.

⭐ **Using this integration?** Please give it a
[star on GitHub](https://github.com/Videobarista/datasat-ap2x-homeassistant).
It costs one click, and it is the only way I can tell that anyone uses it.

## Supported devices

| Device | Status |
| --- | --- |
| Datasat AP20 | Tested |
| Datasat AP25 | Tested |
| Datasat RS20i | Untested. Shares the firmware family and the protocol, so it may work. |

Which optional commands a unit accepts depends on its firmware; see
[Undocumented commands](#undocumented-commands).

## Use cases

- **Showtime from one button**: an automation selects the cinema format, sets
  the fader to 7.0 and unmutes when the server starts the show.
- **Interval and lights**: mute the main outputs and fire a GPIO pulse for the
  house lights when the intermission starts.
- **End of the day**: put the processor in standby, then switch the rack off
  with a smart plug.
- **Keep an eye on the rack**: get a notification when a supply rail or a board
  temperature is out of range, or when the processor stops answering.
- **One dashboard per screen**: the processor next to the projector, the server
  and the lights.

## Entities

| Entity | What it does |
| --- | --- |
| `media_player` | Master fader as volume, mute, format as source, power |
| `number` — Master fader | Fader in front-panel units (0.0–10.0) |
| `number` — Master volume | Volume in dB, if the unit accepts `@VOLUME` |
| `number` — Monitor level | Booth monitor level, 0–100 (`@MONITORLEVEL`) |
| `switch` — Mute | Master mute (`@MUTED`) |
| `switch` — Monitor mute | Booth monitor mute (`@MONITORMUTE`) |
| `switch` — Screensaver | Front panel screensaver, if the unit accepts `@SCR` |
| `button` — Macro … | One button per macro (`@RUNMACRO`) |
| `sensor` — H331/H332/H335 temperature | Board temperatures (`@HEALTH TEMPERATURE`) |
| `sensor` — Last seen | When the processor last answered (disabled by default) |
| `sensor` — IP address | The address Home Assistant uses to reach the processor |
| `binary_sensor` — Connection | On while the processor responds |
| `binary_sensor` — H331…H338 supply fault | Per-board supply rails (`@HEALTH …VOLTS`), only for boards that are fitted |
| `binary_sensor` — CPU supply fault | The H336 `vcpu` flag |
| `binary_sensor` — Phantom power | The H336 48 V rail |

Entity names follow the language of Home Assistant (English and Dutch are
included). *Last seen* changes on every poll, so it starts disabled; enable it
on its entity page if you want it. The device page also shows the processor's
MAC address, firmware version and serial number under *Device info*.

## Undocumented commands

The AP20/AP25 technote (TN-H413 rev D) documents fewer commands than the one for
its sibling RS20i (TN-H413-01), even though both share a firmware family — the
RS20i's `@IDENTIFY` even answers with `AP20`. This integration probes the extra
commands once at setup and enables the matching features only when the unit
actually answers:

| Command | Feature it enables |
| --- | --- |
| `@POWER 0/1` | Real standby control and power state on the media player |
| `@FORMATNAMES` or `@INPUTNAMES` | Format dropdown filled from the unit itself |
| `@MACRONAMES` | A button per macro, without typing names |
| `@VOLUME` | Master volume in dB alongside the fader |
| `@SCR ON/OFF` | Screensaver switch |
| `@PULSE 1-21` | `datasat_ap2x.pulse` service for the GPIO outputs |

A probe costs one command and a few seconds at setup, and a unit that does not
know a command simply does not answer — the feature then stays hidden and the
manual fallbacks in the options are used instead. What was detected is visible
in the integration's diagnostics download.

## Actions

### `datasat_ap2x.pulse`

Fires a 250 ms pulse on one of the processor's GPIO outputs, for example to
trigger masking, lights or an amplifier relay that is wired to the unit.

| Field | Required | Description |
| --- | --- | --- |
| `target` | yes | The processor's media player entity. |
| `gpio` | yes | GPIO output number, 1 to 21. |

```yaml
action: datasat_ap2x.pulse
target:
  entity_id: media_player.datasat_ap20_ap25
data:
  gpio: 3
```

GPIO outputs can switch real hardware, so the action is guarded twice:

- It is **off by default**. Turn on *Allow the GPIO pulse action* in the
  integration's *Configure* dialog for each processor that should accept it.
- Only **administrators and automations** may call it. Users without admin
  rights get an "Unauthorized" error, also from a dashboard button.

The action only has an effect on units whose firmware accepts the `@PULSE`
command. A pulse sent while the processor does not answer fails with a message.

All other control uses the standard media player, number, switch and button
actions of Home Assistant.

## Requirements

Home Assistant 2026.9 or newer.

<!-- ha-marketplace:exclude-start -->
## Installation

Use the *Open in HACS* badge at the top, or add
`https://github.com/Videobarista/datasat-ap2x-homeassistant` as a custom
repository in HACS with category *Integration*. Alternatively, copy
`custom_components/datasat_ap2x` into your Home Assistant `custom_components`
folder. Restart Home Assistant.
<!-- ha-marketplace:exclude-end -->

## Discovery

Home Assistant finds Datasat processors on its own network by their MAC address
(the block `00:50:C2:B2:D` that Datasat registered with the IEEE). A found
processor appears under *Settings → Devices & services* as *Discovered*; choose
*Add* and enter the password, if one is set. A processor in another subnet or
VLAN than Home Assistant is not found: add it by hand. When a processor that is
already set up shows up at a new IP address, Home Assistant updates the address
by itself.

## Configuration

Add a processor by hand via *Settings → Devices & services → Add integration →
Datasat AP20/AP25*:

| Field | Description |
| --- | --- |
| IP address | IP address or host name of the processor. Give it a fixed address (DHCP reservation). |
| Port | TCP control port, 14500 unless it was changed on the unit. |
| NetCmd password | Only when a password is set under *System > Access Control* on the unit. Use the NetCmd password: the integration only needs operator commands. Leave empty if none. |

Home Assistant connects once to check the details and reads the processor's
identification. The same unit is never added twice.

To change the address, port or password later, open the processor under
*Settings → Devices & services* and choose **Reconfigure**. When the password
on the unit changes, Home Assistant asks for the new one by itself
(re-authentication).

## Options

Under **Configure** on the processor's integration entry:

| Option | Default | Description |
| --- | --- | --- |
| Formats, fallback | empty | Comma-separated format names, exactly as on the unit. Only used when the unit cannot list its formats itself. |
| Macros, fallback | empty | Comma-separated macro names; each gets a button. Only used when the unit cannot list its macros itself. |
| External power switch | none | A `switch`, `input_boolean` or `light` that feeds the processor, such as a smart plug or relay. |
| Macro after powering on | none | Runs after the processor is switched on, for example to set a default format and fader level. |
| Macro before powering off | none | Runs before the processor is switched off, for example to mute the outputs first. |
| Allow the GPIO pulse action | off | Lets administrators and automations use `datasat_ap2x.pulse`. |
| Poll interval | 10 s | How often the state is read, 2 to 300 seconds. |

Names must be printable ASCII without `@`, up to 64 characters; the dialog
refuses anything else. For example:

```
Formats:  Digital Cinema, HDMI 1, HDMI 2, Non-Sync
Macros:   Showtime, Interval, Clean-up
```

## About power control

`media_player.turn_on` and `turn_off` use whatever the unit and your setup make
available, in this order:

1. **`@POWER`**, if the probe found it. This is the processor's own standby
   mode; leaving standby takes about 15 seconds before it is operational again.
2. **An external power switch**, if you point the option at a smart plug or
   relay that feeds the processor. Note the usual rack order: mute or power down
   the amplifiers first, then the processor.
3. **Power macros**, if a technician programmed them on the unit.

All three can be combined. Without any of them the power buttons stay hidden.
A processor that does not answer on port 14500 is shown as *off* by the media
player, so a dashboard stays calm when the rack is switched off at night. The
controls and sensors that need an answer from the unit (fader, mutes, macros,
temperatures) are unavailable until it answers again. *Connection* and *Last
seen* show what happened.

The same goes for a single value that the unit does not report while it is on:
the slider or switch for it is unavailable, and the media player hides its
volume or mute control, until the unit reports it. Nothing is ever sent from a
value that was not read from the processor.

## How data is updated

The integration keeps one TCP connection open to the processor and polls it
every 10 seconds by default (see *Poll interval*): power, fader, mute, format,
monitor level and monitor mute. Temperatures and supply voltages change slowly
and are read about once a minute. Changes made on the front panel or by another
controller show up in Home Assistant at the next poll. After a command, the
state is read again straight away. A dropped connection is reopened at the next
poll.

## Examples

Showtime: select the cinema format, set the fader and unmute when the show
starts.

```yaml
automation:
  - alias: "Screen 3: showtime"
    triggers:
      - trigger: state
        entity_id: input_boolean.screen_3_show
        to: "on"
    actions:
      - action: media_player.select_source
        target:
          entity_id: media_player.datasat_ap20_ap25
        data:
          source: "Digital Cinema"
      - action: number.set_value
        target:
          entity_id: number.datasat_ap20_ap25_master_fader
        data:
          value: 7.0
      - action: media_player.volume_mute
        target:
          entity_id: media_player.datasat_ap20_ap25
        data:
          is_volume_muted: false
```

Warn when a supply rail goes out of range:

```yaml
automation:
  - alias: "Screen 3: processor supply fault"
    triggers:
      - trigger: state
        entity_id:
          - binary_sensor.datasat_ap20_ap25_h331_supply_fault
          - binary_sensor.datasat_ap20_ap25_cpu_supply_fault
        to: "on"
    actions:
      - action: notify.notify
        data:
          message: "The Datasat processor in screen 3 reports a supply fault."
```

Entity ids depend on the name of your processor; check them under
*Settings → Devices & services*.

## Known limitations

- **No audio metering.** The remote command API exposes settings and health
  data only, with no level or metering command.
- **No push updates.** The processor does not report changes by itself, so a
  change on the front panel shows up at the next poll.
- **Formats and macros are read at setup.** After a technician adds or renames
  formats or macros on the unit, reload the integration to see them.
- **Screensaver state is assumed.** The unit cannot report whether the
  screensaver is showing. The switch is *unknown* until Home Assistant sets it,
  then shows the last state Home Assistant set.
- **Waking from standby takes about 15 seconds**, and a processor switched on at
  the mains takes longer. Commands in that time fail with a message.
- **Discovery only works on Home Assistant's own network.** A processor in
  another subnet or VLAN must be added by hand.
- **Unencrypted protocol.** The password and every command travel in plain text;
  see [Network hardening](#network-hardening).

## Troubleshooting

| Problem | What to check |
| --- | --- |
| *Cannot reach the processor* when adding it | Is the unit switched on, is the IP address right, and is TCP 14500 open from Home Assistant? Try `nc -vz <processor-ip> 14500` from a computer on the same network. |
| *The processor rejected the password* | Use the NetCmd password from *System > Access Control* on the unit. Leave the field empty if no password is set. |
| *Something answers, but not like a Datasat processor* | Another device has this address, or the port is not 14500. |
| The media player is off and the controls are unavailable | The processor does not answer: switched off at the rack, a network problem, or another address. *Connection* is off and *Last seen* shows the last answer. The log has one info line for when it stopped answering. |
| No format list or no macro buttons | The firmware cannot list them. Fill in the fallbacks under *Options*. |
| A command fails with *did not accept the command* | The unit refused it, for example a macro that was renamed on the unit. Reload the integration to read the names again. |
| A repair issue about the Setup password | Set a NetCmd password on the unit, then use **Reconfigure** to enter it. |
| The processor is not discovered | It is in another subnet or VLAN than Home Assistant. Add it by hand. |

For a bug report, attach the **diagnostics** download from the processor's
device page (password, address, MAC address, serial number and site names are
left out) and, if you can, a debug log (see below).

## Logging

A processor that is switched off is normal operation, not a fault: the log gets
one info line when it stops answering and one when it is back, never a warning
or an error. A command that cannot be done fails with a message in Home Assistant
instead of an error in the log. Problems with a unit that *is* answering, such
as an unexpected response, are logged as a warning once, not on every poll.

The debug log shows every command and reply, except the password and the
replies that identify the unit (MAC address, serial number, site names).

To follow what goes over the wire:

```yaml
logger:
  logs:
    custom_components.datasat_ap2x: debug
```

## Security

The integration treats the processor's control port as untrusted in both
directions:

- **Nothing unsafe is sent.** Format names, macro names and the password are
  checked before they reach the unit, and a format can only be selected from the
  unit's own list, so no name can carry a second command.
- **Nothing unexpected is believed.** Replies are limited in length and must
  belong to the command that was sent. A reply that does not fit closes the
  connection, so the next poll starts clean instead of reading shifted values.
  Out-of-range and non-numeric values are treated as unknown.
- **Volume steps are taken from the fader as it is now**, read just before the
  step, so a level changed on the front panel never makes the volume jump. If
  the unit does not report its fader, the step is refused with a message and
  nothing is sent.
- **No guessed values.** Every command is built from what the processor itself
  reported and what you entered. A value the unit did not report is shown as
  *unknown*, and its control is unavailable until the unit reports it.
- **Admin-only GPIO action.** `datasat_ap2x.pulse` can switch real hardware, so
  only administrators and automations may call it, and only after it is
  switched on in the options.
- **Least privilege.** Use the NetCmd password: the integration only needs
  operator commands. If Home Assistant logs in with the Setup password, a repair
  issue says so.
- **Nothing is opened.** The integration listens on no port and only connects
  out to the processor.

### Local only

The integration only talks to your processor, never to the internet or any
other service. Two automated checks back the **Local only** badge:

- [`scripts/check_local_only.py`](scripts/check_local_only.py) reads the code
  without running it. It fails on cloud settings in the manifest, on any
  connectivity other than *Local network*, on any
  discovery other than the DHCP matchers below, on any library outside a short
  allowlist, on listening sockets, HTTP sessions, subprocesses and hard-coded
  addresses, and on any connection other than the one TCP connection to the host
  and port you configured.
- [`tests/test_local_only.py`](tests/test_local_only.py) runs the real client
  against a simulated processor and records every connection during the config
  flow, setup, polling and commands. All of them must go to the configured host
  and port.

Two deliberate exceptions, both inside Home Assistant:

- If you set the optional **power switch**, the integration switches that entity
  through a Home Assistant action. The static check makes sure it can only be a
  `switch`, `input_boolean` or `light`, and the test checks that nothing else is
  called.
- **DHCP discovery** is done by Home Assistant itself, which watches the local
  network. The integration only tells it what a Datasat processor looks like:
  the MAC address block Datasat registered with the IEEE. The check allows
  exactly those matchers.

The **IoT class** badge is read live from the manifest: `local_polling` means
Home Assistant asks the processor for its state over your own network. The
manifest also declares its connectivity as *Local network*, so the integration
shows up under that filter in Home Assistant's Marketplace.

This covers the integration itself; what Home Assistant does (for example its
optional analytics) is up to your Home Assistant settings.

### Network hardening

The protocol itself is unencrypted and the integration cannot change that: the
password and every command travel in plain text. Protect the processor on the
network:

| From | To the processor | |
| --- | --- | --- |
| Home Assistant | TCP 14500 (control) | allow |
| Other controllers (e.g. Bitfocus Companion) | TCP 14500 | allow |
| One management computer | VNC (TCP 5900 by default) | allow |
| Everything else | anything | block |
| The processor | the internet and other networks | block |

- Put the AV equipment in its own VLAN and give the processor a fixed address
  (DHCP reservation).
- The processor runs a **VNC server** that gives full control of the touch
  screen; the setup menus are protected only by the Setup password.
- Network firmware updates fetch from Datasat's servers. Open internet access
  only for an update, or update from a USB stick instead.
- Set both a NetCmd and a Setup password on the unit.
- To see which ports the unit really opens, scan it once from a computer on the
  same network, for example `nmap -Pn -p- <processor-ip>`.

See [SECURITY.md](SECURITY.md) for how to report a vulnerability.

## Removal

1. Go to **Settings → Devices & services** and open **Datasat AP20/AP25**.
2. Open the menu (three dots) next to the processor and choose **Delete**.
3. To remove the files as well: in HACS, open **Datasat AP20/AP25** and choose
   **Remove**, or delete `custom_components/datasat_ap2x` for a manual
   installation. Restart Home Assistant afterwards.

Nothing is changed on the processor itself. If you set a NetCmd password only for
Home Assistant, you can clear it under **System > Access Control** on the unit.

## Quality scale

This integration is aligned with the **Gold** tier of the
[Home Assistant integration quality scale](https://developers.home-assistant.io/docs/core/integration-quality-scale/),
including all Bronze and Silver rules. Home Assistant only grades integrations
that ship with Home Assistant itself, so this is a self-assessment, not an
official rating. The status per rule, with the reason for every exemption, is
recorded in [`quality_scale.yaml`](custom_components/datasat_ap2x/quality_scale.yaml).
The tests cover more than 95% of the code; the Tests workflow fails below that.

Two rules are exempt: *dynamic devices* and *stale devices*, because one entry
is always one processor.

One choice is deliberate: a processor that does not answer during setup is not
treated as a setup failure, because these units are switched off at the rack
every day. The entry loads, the media player shows the processor as off, and the
other controls are unavailable until it answers. A rejected password starts
re-authentication.

## License

[MIT](LICENSE). Datasat and AP20/AP25 are trademarks of their respective
owners; this project is not affiliated with or endorsed by Datasat Digital
Entertainment.
