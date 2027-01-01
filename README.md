# home-asistant-daikin_madoka

[![CI](https://github.com/OMendozaG/home-asistant-daikin_madoka/actions/workflows/ci.yml/badge.svg)](https://github.com/OMendozaG/home-asistant-daikin_madoka/actions/workflows/ci.yml)
[![Validate](https://github.com/OMendozaG/home-asistant-daikin_madoka/actions/workflows/validate.yml/badge.svg)](https://github.com/OMendozaG/home-asistant-daikin_madoka/actions/workflows/validate.yml)
[![MIT license](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**Hardware testing preview [v3.16.3b5](https://github.com/OMendozaG/home-asistant-daikin_madoka/releases/tag/v3.16.3b5)** · [Installation and testing guide in Spanish](docs/pruebas-es.md)

Fork of [dasimon135/daikin_madoka](https://github.com/dasimon135/daikin_madoka).
A BRC1H accepts one Bluetooth client. The new **On-demand connection**
option frees the link between operations so Madoka Assistant can take a turn.
On-demand is now the default. Saved choices take precedence. This preview needs testing with real
hardware. Hardware reports in the original guide below refer to upstream.

![A Daikin BRC1H Madoka thermostat mounted on a wall](images/madoka.png)

## Install the preview

**Already using this fork?** Update it from its Marketplace listing, restart
Home Assistant and reload the dashboard in the browser.

**Switching from the original Daikin Madoka?** Keep the configured integration, its device,
entity IDs, automations and Bluetooth keys. Make a full Home Assistant backup,
pause automatic updates for the original package and pause climate automations.
Download [daikin_madoka.zip](https://github.com/OMendozaG/home-asistant-daikin_madoka/releases/download/v3.16.3b5/daikin_madoka.zip).
Move the old `/config/custom_components/daikin_madoka` folder **outside**
`custom_components`, then extract the ZIP into a fresh folder at the same path.
Check that `/config/custom_components/daikin_madoka/manifest.json` contains
`3.16.3b5`. Restart Home Assistant. To roll back, select persistent mode, restore
the saved folder and restart, or restore your full backup. A store update of
the original can overwrite a manual installation.

**Fresh installation** with no other package managing this domain

- [Marketplace](https://www.home-assistant.io/integrations/marketplace/#custom-repositories)
  (Core 2026.11+): Settings → Marketplace → Add from link. Connect GitHub
  if asked. Enter `https://github.com/OMendozaG/home-asistant-daikin_madoka`,
  select Add and open the repository. Use ⋮ → Install another version →
  `v3.16.3b5`. If only `main` is available, it installs from the current
  component directory and can change between releases. For the exact preview
  use the ZIP above. A 404 for `releases/download/main/daikin_madoka.zip`
  indicates old repository metadata.
- [HACS](https://www.hacs.xyz/docs/faq/custom_repositories/) on earlier systems:
  HACS → ⋮ → Custom repositories. Paste the same URL, choose Integration
  and add it. Open the fork, enable beta versions if needed, select
  `v3.16.3b5` and download. Restart HA and follow [Setup](#setup).
- This is a custom repository, outside the general catalog. The domain
  `daikin_madoka` deliberately stays unchanged. Two repositories cannot
  own it in [Marketplace](https://contributors.home-assistant.io/marketplace/).
  A separate domain would require a new entry, registry migration, changes to
  discovery and the card, and protection from simultaneous access. Bluetooth
  bonds belong to the adapter or proxy. A new domain would not transfer them.

## Choose the connection mode

Open **Settings → Devices & services → Daikin Madoka → Configure**.
The choice applies to every device in the entry, including legacy entries.
Saving a mode change reloads the entry. No YAML or new pairing is required
when the current path still has a valid bond.

| Mode | Poll interval | Behavior |
| --- | --- | --- |
| Persistent connection | 10–600 s | Upstream connection, availability, recovery and post-write refresh behavior. |
| On-demand connection (default) | 60–600 s, default 300 s | Setup and scheduled reads release Bluetooth when finished. Commands can share a connection. |

A 300 s interval still lets an automation send `climate.set_temperature` now.
Mode, power and both setpoints in a single action share one session. A fresh
read supplies the current mode, differential and limits before the setpoint
write. Use one combined action where possible. Separate actions queue for up
to 30 s, then expire. A device may take a few seconds
to advertise again after disconnecting. A command has a 120 s budget after
acquiring the lock, plus bounded cleanup. No failed command is replayed.
The following options are enabled by default.

- **Connect to apply changes** opens Bluetooth immediately. With it off,
  a command can use an existing connection only. A disconnected command
  fails immediately and is never saved for a later poll.
- **Auto-disconnect after changes** keeps the link for 15 seconds from
  the last verified command (0–120 s). Zero releases it immediately once
  queued work finishes. Failures and unload bypass the delay.
- **Poll after changes and restart the interval** uses the full post-write
  read to verify the result, fetch any due energy and thermistor data and
  restart the poll timer. A poll queued behind that read shares its result.
  With this off, only changed registers are checked. The next poll stays due.
- **Sync when opening the Madoka panel** requests a normal refresh, connecting
  if needed. The dial triggers it on first display, a tile on opening its
  details. The bundled frontend also listens for HA's `hass-more-info` event
  for the selected climate entity. This requires the card resource to be
  loaded and the event to reach the page. Direct links and third-party views
  can bypass it. Repeated openings within 15 seconds are grouped per browser.
  Disable this option to avoid taking the phone's slot when looking at HA.
  The visual card editor can also disable sync for an individual card.

On `main` (after `v3.16.3b5`), the climate entity shows the requested HVAC mode
and fan speed while the device is responding in either connection mode.
The bundled Madoka card
highlights each pending selection in pulsing blue (steady blue with reduced
motion). Each button returns to its normal colour after its own readback.
Home Assistant's built-in selectors use their own styling.

`hvac_mode_pending` and `fan_mode_pending` identify the settings awaiting
confirmation. `command_pending` and HA's `assumed_state` cover all active
previews, including on-demand temperature changes. You can still adjust the
target while connecting. If verification fails, the preview clears and the
device reading is shown again. On-demand connections also mark the data
stale. Automations that need confirmed values should wait for
`command_pending` to clear and check `data_stale` when available.

## Manual control timestamps

Each thermostat provides two sensors and matching climate attributes.

| Sensor and attribute key | When the timestamp advances |
| --- | --- |
| **Last manual control** (`last_manual_control`) | A user changes a setting directly in Home Assistant or the integration detects an external change. |
| **Last external manual control** (`last_external_manual_control`) | A setting changes outside this integration, for example on the wall controller or in the manufacturer's app. |

Home Assistant generates each sensor's entity ID from its translated name
when first registered. Existing entity IDs stay unchanged. The attribute
keys above remain in English.

A Home Assistant call counts as manual when it has a user
ID and no parent context. Automations and calls without a user leave both
timestamps unchanged. Only a confirmed difference counts. The first reading
sets a baseline and each timestamp stays unknown until its first change.
Both timestamps survive reloads and restarts.

```jinja
{{ state_attr('climate.madoka', 'last_manual_control') }}
{{ state_attr('climate.madoka', 'last_external_manual_control') }}
```

Both connection modes track power, mode, heating and cooling targets and
fan speeds. Room temperature, runtime and display settings are ignored.
A read confirming a local command also absorbs any settings the unit
adjusts alongside it. Partial verification updates only the fields read.

The time records when Home Assistant detected the change. A device schedule
can look like a manual adjustment. A change reversed between polls can go
undetected. No extra Bluetooth reads are needed.

## On-demand diagnostics and error handling

The existing **Connection status** sensor remains readable when the link is down.
**Detailed connection status** is off by default, including after an upgrade.
Successful routine polls leave this sensor alone. Commands and Reconnect
update `last_action_result` (success, failed or cancelled) and `last_action_at`
once at completion. A failed poll and subsequent recovery remain visible.
The climate entity and both manual control sensors still update normally.

Enable the option under **Configure** to see each connection step, poll
timestamps and failure counts. It takes effect without a restart or an extra
Bluetooth connection. Enable it for existing automations that use these details.
Use the translated labels in the UI or these raw states in automations.

| State | Meaning |
| --- | --- |
| `idle` | Ready. With details off, the link may still be open for reuse. |
| `connecting` / `connected` | Opening a session / active exchange with details enabled. |
| `busy_or_unreachable` | No usable route, no advertising or a timeout. HA cannot tell whether the phone is responsible. |
| `connection_error` | Communication, readback or cleanup failed. Check `last_error`. |
| `authentication_error` | Pairing was refused, stalled or suspended. Check Repairs and the existing bond before using Reconnect. |

### Last update and retained readings

The **Last update** diagnostic sensor shows the date and time of the last
complete device poll, even when detailed connection diagnostics are off.
It advances after a full read, including a verified full read after a command.
Opening or closing Bluetooth, checking only the changed settings, skipping a
poll or missing a previously reported feature leaves the timestamp unchanged.
Optional energy and thermistor probes count when due.

Indoor and outdoor temperatures, enabled thermistors, unit fault indicators
and the last connection source retain their last confirmed values between
sessions. A new reading can clear an active fault. Connection status and
signal strength still reflect the link and Home Assistant's Bluetooth tracker.
These readings and the timestamp are kept in memory per device. After a reload
or restart, wait for the first successful poll.

The connection status attributes include `connection_mode`, `last_poll` (pending/success/failed)
and `data_stale`. Detailed mode adds `last_successful_poll` (UTC),
`consecutive_failed_polls` and `last_error` in both connection modes.
A full verified command read counts as a successful poll.
A partial check leaves polling diagnostics unchanged. The **Data may be stale**
problem binary sensor and the climate entity's `data_stale` attribute need
no custom card. Check them before using cached values to drive automation.
For an external Xiaomi thermometer also check the source sensor's availability,
use hysteresis and only send a changed target.

The last complete snapshot stays available through failed polls. The first
failure and every tenth failure produce a warning. A successful poll clears
the streak. The normal connection budget, pairing quarantine and 15-minute
backoff still apply. Two consecutive failed command connections also pause
new command attempts for one minute. Closing the phone app allows a later
poll to recover. Avoid repeatedly pressing Reconnect, which explicitly
permits pairing. A rejection can require user intervention.

A failed write or mismatched readback raises a Home Assistant action error
and retains the previous snapshot. The physical change may already have
happened. Check the controller or wait for a successful read. The filter
reset timer is write-only, so only its indicator can be checked. Optional
energy and thermistor probes follow their existing independent schedules.
A missing previously observed regular feature invalidates the snapshot.
A slow unit may report the previous value during immediate verification.

Confirmed HVAC values live in memory. A reload or restart starts unavailable
until the first valid read. Restoring displayed numbers alone would omit raw
registers, limits and capability flags needed for safe writes. Upstream
runtime counter restoration and persistent pairing protections are unchanged.

## Manual acceptance checks

1. Record entity IDs and readings with the existing adapter and the phone
   disconnected. Confirm persistent mode still polls, accepts actions and
   keeps the link. Switch to on-demand at 300 s.
2. Enable **Detailed connection status**. Watch one initial read and one
   scheduled poll finish in `idle`. Connect
   Madoka Assistant during the gap. Hold the connection over the next poll,
   change a setpoint on the phone and check stale status, retained readings,
   warning and failure count. Try one HA command while occupied. Check that
   an error does not turn into a delayed write. Close the app and confirm
   automatic recovery, the physical value and the new timestamp.
3. Exercise power, mode, fan and single/dual targets from HA and a script.
   Compare each result with the physical controller. A dashboard change should
   advance only **Last manual control**. A change on the wall controller should
   advance both after the next poll. Verify that an automation advances neither.
   Change mode and fan speed in quick succession. Check that the selected
   buttons turn blue immediately, then settle independently as each reading
   arrives. Test a reload during polling.
   Restart with the phone connected, then
   release it. Verify no fabricated state, duplicate entities or pairing loop.
4. Repeat on each adapter or proxy separately. See the [detailed checklist](docs/pruebas-es.md)
   for VirtualBox, rollback and reporting. Stop immediately on unexpected pairing prompts.

On-demand uses the HA Bluetooth stack, including compatible active ESPHome
proxies. BlueZ can expose a local paired flag. ESPHome relies on previously
recorded authenticated sources. A legacy entry without proxy history should
first establish a known route in persistent mode or be configured per device.
The library calls `pair()` on connection to establish encryption. BlueZ skips
new pairing on an existing bond. A proxy that lost a previously recorded key,
or a backend that cannot identify the actual path, may still prompt. This
fork never requests unpairing. The independent ESPHome bridge firmware below
owns its own link and does not implement this option.

## Upstream setup and hardware reference

The following guide covers the inherited features and persistent behavior.
For this preview, follow the installation instructions above.

## Will this work for me?

**Your thermostat.** The European BRC1H is the one that has been tested, on
several units. Other variants are unconfirmed, and two are known or reported not
to be controllable over Bluetooth: the BRC1H71 (North America) and the BRC1HHDAK
(Altherma 3). See
[Only the European BRC1H is validated](#only-the-european-brc1h-is-validated).
Daikin VAM ventilation units work too; that part was contributed and tested by
someone who owns one.

**Bluetooth range.** Something has to be within Bluetooth range of the
thermostat — either the machine running Home Assistant, or an ESP32 board
sitting in the same room and acting as a Bluetooth proxy.

**The step people get stuck on.** The BRC1H ignores any Bluetooth link that has
not been *paired* — silently, with no error. If you go through an ESP32 proxy,
the ready-made "Bluetooth Proxy" firmware **cannot do that pairing**: you have
to add a few lines to its configuration and reflash it. It takes five minutes
and [the lines are given below](#requirements), but it is not optional.

**What it will not do.** The thermostat is read by polling, about once a minute,
so a change made on the wall panel takes a moment to show up in Home Assistant.
And some settings are locked by the indoor unit itself — no app, official or
otherwise, can change those. Both are explained under
[Known limitations](#known-limitations).

---

## Two ways to do it

**Most people want Option 1**: a normal Home Assistant integration, installed
from HACS, that reaches the thermostat through whatever Bluetooth you already
have. Discovery, options and diagnostics all live inside Home Assistant.

**Option 2 is a dedicated bridge**: an ESP32 running ESPHome that owns the
thermostat and hands it to Home Assistant. Pick it if you would rather give this
device its own board, or if you already run everything through ESPHome.

| | Option 1 — HA integration | Option 2 — ESPHome |
|---|---|---|
| Extra hardware | none, if Home Assistant is already in range | an ESP32 board |
| Installed from | HACS | the ESPHome dashboard |
| HA in a container or VM | fine through a proxy; a local adapter needs D-Bus set up | fine either way |

Both are equally capable — this is a matter of where you want the device to live.

---

## Option 1 — Home Assistant integration

The integration reaches the thermostat over Bluetooth, through a local adapter
or an ESPHome Bluetooth proxy, using the
[pymadoka](https://github.com/dasimon135/pymadoka) library.

### Installation

Follow [Install the preview](#install-the-preview) above.

### Setup

If a thermostat is advertising nearby (directly or via a Bluetooth proxy), Home Assistant will discover it and offer to add it — just confirm, optionally give it a name, and pick the **appliance type** (*thermostat* for a regular heat/cool unit, or *ventilation* for a VAM/HRV). Otherwise go to **Settings → Devices & Services → Add Integration → Daikin Madoka** and pick it from the dropdown (or type its MAC address).

The poll interval (default 300 s) can be changed from the integration's **Configure** dialog.

### What you get in Home Assistant

One device per thermostat, carrying:

- a **thermostat control** — mode, target temperature, fan speed, and the
  temperature the unit currently reads (separate heating and cooling setpoints
  in AUTO mode, on units configured for a range);
- **indoor and outdoor temperature** as their own sensors (a ventilation unit is
  indoor-only, so it gets no outdoor sensor);
- **running hours** — how long the unit has been on in total, kept across
  restarts. It counts in poll-sized steps, so treat it as a trend, not a stopwatch;
- **electricity used** — daily, weekly and yearly totals the thermostat keeps by
  itself, on units that report them. It is off by default: open the
  integration's **Configure** dialog and tick **Read energy consumption**. The
  six sensors exist only while it is on, and changing it reloads the entry
  (the thermostat reconnects within a few minutes). Today's figure refreshes
  during a full poll at least five minutes after the last reading. The older
  totals refresh once a day. **Energy today** is the one to pick in the Energy dashboard; the other
  five are plain read-outs. Not every indoor unit keeps these counters. An
  FBA140A indoor unit with one BRC1H reports them
  ([#166](https://github.com/dasimon135/daikin_madoka/issues/166)); one
  that does not answers with an empty value, the integration says so once in
  the log and stops asking, and the sensors stay empty while everything else
  carries on;
- a **filter alert**, and a **button to clear it** once you have cleaned the filter;
- **screen brightness**, 0 to 19.

Four more sit under the device's diagnostics, because you only need them when
something is wrong:

- **signal strength** (switched off until you enable it), and **which proxy is
  currently serving the thermostat**;
- a **connection status** that tells the failures apart instead of just saying
  "unavailable": `not_advertising` means nothing can see the thermostat at all —
  range, or power; `needs_pairing` means a proxy was actively refused and you
  need to pair it again; `pairing_slow` means the handshake keeps timing out,
  often just a busy proxy. These keep reporting when every other entity has gone
  `unavailable`, which is precisely when you want them;
- a **Reconnect** button that drops the Bluetooth link and builds it again.

### Ventilation units (VAM / HRV)

If you set the appliance type to **ventilation**, the `climate.*` entity adapts
to a VAM (Ventilation Air Management / heat-recovery unit): it exposes **Off** and
**Fan only** modes, a **fan speed** (Low/High) and a **preset** selecting how the
unit routes air — *Auto*, *Heat exchange* or *Bypass*. There is no temperature
setpoint, since a VAM only ventilates. The unit is indoor-only, so no outdoor
temperature sensor is created — the indoor temperature is reported by the
`climate.*` entity and by `sensor.*_indoor_temperature`. Remaining VAM-specific
features (filter, air quality) are not mapped yet —
see [docs/reverse-engineering-vam.md](docs/reverse-engineering-vam.md) to help capture them.

### Requirements

The BRC1H requires an **authenticated (MITM) pairing** — it silently ignores every command, and even notification subscriptions, on an unauthenticated link. How you satisfy that depends on your Bluetooth path:

#### Via an ESPHome Bluetooth proxy (validated on hardware)

The **stock bluetooth-proxy firmware cannot pair with the BRC1H** (it runs `io_capability: none` and nothing answers the numeric-comparison confirmation). Add this to the proxy's YAML and reflash:

```yaml
# io_capability enables the pairing the BRC1H requires. No sdkconfig option is
# needed: the Bluedroid stack already ships with SMP enabled and persists bonds
# to NVS by default (CONFIG_BT_BLE_SMP_ENABLE and
# CONFIG_BT_BLE_SMP_BOND_NVS_FLASH are both default y).
#
# max_connections is NOT optional. esp32_ble allows 3 connections by default
# and bluetooth_proxy reserves all 3 (connection_slots), so a responder below
# finds no slot: ESPHome only WARNS at compile time ("BLE components require 4
# connection slot(s) but only 3 configured"), the ble_client fails at boot, and
# its trigger never runs. Count 3 for the proxy plus 1 per responder, and
# RE-COUNT every time you add a thermostat to this proxy: a number that was
# right for one responder is wrong for two, and the build still succeeds.
# Slots plus responders cannot exceed 6 (ESP-IDF's GATT app limit), whatever
# max_connections says: see docs/esphome-proxy.md for more than 3 thermostats.
esp32_ble:
  io_capability: display_yes_no
  max_connections: 4   # 3 proxy slots + 1 responder

# Pairing responder: never connects (auto_connect: false), only auto-confirms
# the numeric-comparison pairing for the thermostat's address.
ble_client:
  - mac_address: "AA:BB:CC:DD:EE:FF"   # your BRC1H MAC
    id: madoka_pairing
    auto_connect: false
    on_numeric_comparison_request:
      then:
        - ble_client.numeric_comparison_reply:
            id: madoka_pairing
            accept: true
```

Then add the integration: on the first connection the thermostat shows a pairing prompt on its display — **accept it within a few seconds**. Notes:
- The bond is stored **per proxy**: if several proxies can reach the thermostat, each one triggers its own (one-time) pairing prompt, and each needs the YAML above.
- If pairing loops (prompt appears, then fails, then re-appears), un-pair on the thermostat (Bluetooth menu → forget) and retry.

##### When a thermostat stops connecting

A thermostat that has been added always loads, even when it cannot be reached: its entities go `unavailable` and Home Assistant keeps retrying in the background, rather than the device disappearing from the UI. Read `sensor.*_connection_status` first — it stays available and says which problem you have. Then, in order of effort:

1. **`not_advertising`** — nothing to re-pair: the thermostat is off, out of range, or its proxy is down.
2. **`pairing_slow`** — the handshake keeps timing out. Often a congested proxy; Home Assistant slows its attempts to one every 15 minutes and recovers on its own. Reloading the proxy's config entry frees stale connection slots and frequently fixes it.
3. **`needs_pairing`** — a proxy explicitly refused the bond, which only a human at the thermostat can fix. Home Assistant raises a repair with a **Fix** button that walks you through it (stand at the thermostat, submit, accept the prompt on its screen). The device's **Reconnect** button does the same thing from the dashboard; the repair also works when the device has no entities at all.

Remember the bond is per proxy: re-pairing restores one path, and another proxy may still need its own prompt.

📘 **Reference proxy setup**: for the complete, annotated configuration — including a pairing responder per thermostat that pushes the 6-digit pairing code to Home Assistant as a notification (so you know *which* thermostat is pairing through *which* proxy), the passive-proxy alternative, and a troubleshooting table for multi-proxy homes — see **[docs/esphome-proxy.md](docs/esphome-proxy.md)**.

#### Via the HA host's own adapter

> ℹ️ **Reported working by users, not tested here** (all thermostats here sit
> behind ESPHome proxies). A user runs three BRC1H this way on Home Assistant
> OS with a Raspberry Pi 4's built-in adapter
> ([#149](https://github.com/dasimon135/daikin_madoka/issues/149#issuecomment-7475975259)),
> and the sequence below paired a BRC1H52W on another Pi
> ([#172](https://github.com/dasimon135/daikin_madoka/issues/172#issuecomment-7498250902)).

The config flow cannot pair over the local adapter by itself: the BRC1H only
accepts a pairing confirmed with its 6-digit code, and Home Assistant registers
no Bluetooth pairing agent to offer that confirmation. On its own, setup is
refused with nothing on the thermostat's screen
([#143](https://github.com/dasimon135/daikin_madoka/issues/143),
[#172](https://github.com/dasimon135/daikin_madoka/issues/172)). Pair the
thermostat once from the host with `bluetoothctl`, then finish the setup in
Home Assistant.

**Reaching `bluetoothctl` on Home Assistant OS:** install the official
**Terminal & SSH** app and open it from the sidebar. `bluetoothctl` is
available there and talks to the host's Bluetooth stack.

**Before you start:** stand next to the thermostat with its screen awake, and
close the Daikin app on any phone nearby (a phone connected to the BRC1H blocks
the pairing).

```bash
bluetoothctl
agent KeyboardDisplay
default-agent
remove <MAC_ADDRESS>     # only if the host already knows the thermostat
scan on
# wait until the BRC1H shows up, then:
scan off
pair <MAC_ADDRESS>
# the terminal shows the code and asks to confirm: type yes AND confirm
# on the thermostat right away, it times out after a few seconds
info <MAC_ADDRESS>       # check Paired: yes and Bonded: yes
trust <MAC_ADDRESS>
disconnect <MAC_ADDRESS>
exit
```

Then add the thermostat in Home Assistant (or submit the setup that was
waiting).

Without `agent KeyboardDisplay` and `default-agent`, no code appears on the
thermostat and it hangs up after a few seconds
(`Connection terminated by remote user`, `AuthenticationCanceled`).

If `pair` fails with `AuthenticationFailed`, the thermostat still holds an old
bond, for example after the host was reinstalled: forget the pairing in the
thermostat's Bluetooth menu (in one case, cutting the unit's power at the
breaker for a minute was needed), then try once more. A built-in adapter has a
short range: if the BRC1H does not show up during the scan, or the link drops
during pairing, the ESPHome proxy above is the supported answer, not more
attempts on the local adapter.

> If running HA in Docker: mount `/var/run/dbus/system_bus_socket` and run in privileged mode.

#### If pairing has already failed several times

This applies to **both** routes above.

After a handful of failed attempts the BRC1H's Bluetooth stack stays jammed and
refuses even a correct configuration, so every retry past the first few tells
you nothing. Clearing it takes both sides:

1. **On the thermostat**: Bluetooth menu → forget the pairing, then toggle
   Bluetooth off and on again.
2. **On the host or proxy**: drop the stored bond too — `remove <MAC_ADDRESS>`
   in `bluetoothctl`, or reflash the ESP32. A host that reports
   `Bonded: yes` after a *failed* pairing has kept a key from that attempt and
   will reuse it.
3. Then make **one** attempt, and confirm on the thermostat screen within a few
   seconds. Retrying in a loop is what puts it back into the jammed state.

---

## Option 2 — ESPHome (ESP32 Proxy)

An ESP32 bridges the Bluetooth connection over WiFi. HA talks to the ESP via the standard ESPHome API — no special configuration needed on the HA side.

> ⚠️ **Upgrading from a ref before the shared transport landed**: add
> **`madoka_base`** to your `components:` list, next to `madoka` or
> `madoka_vam`. The BLE transport the two components used to carry a copy of
> each now lives in that third component, and ESPHome only copies the
> components you list. Nothing else changes — your existing node keeps running
> its current firmware until you recompile, and if you forget, the build stops
> with `Component not found: madoka_base` rather than misbehaving.

### Minimal config

```yaml
external_components:
  - source:
      type: git
      url: https://github.com/dasimon135/daikin_madoka
      ref: v3.12.1
      path: esphome/components
    components: [madoka, madoka_base]

# The BRC1H only accepts an authenticated (MITM) link, established through a
# numeric comparison. Both lines below are required — see the note after this
# config for what happens if either is missing.
esp32_ble:
  io_capability: display_yes_no

esp32_ble_tracker:
  scan_parameters:
    interval: 320ms
    window: 30ms
    active: true

ble_client:
  - mac_address: "AA:BB:CC:DD:EE:FF"
    id: my_madoka
    # Answers the thermostat's numeric-comparison request. Without this the
    # pairing starts, nothing confirms it, and the link fails.
    on_numeric_comparison_request:
      then:
        - ble_client.numeric_comparison_reply:
            id: my_madoka
            accept: true
    on_disconnect:
      then:
        - delay: 10s
        - ble_client.connect: my_madoka

climate:
  - platform: madoka
    name: "Living Room"
    ble_client_id: my_madoka
    update_interval: 15s
```

> ### Pairing: why both lines matter
>
> The BRC1H pairs by **numeric comparison** — both sides show a 6-digit code
> and each confirms it matches. It silently ignores every command, and even
> notification subscriptions, on an unauthenticated link.
>
> - **`io_capability: display_yes_no`** lets the ESP32 take part in that
>   exchange at all. The default (`none`) cannot, and `keyboard` offers
>   passkey *entry* — a different pairing model the thermostat never asks for.
> - **`on_numeric_comparison_request`** answers it. Without the responder the
>   pairing starts, the confirmation is never given, and the connection ends
>   as `AuthenticationCanceled` — often without any prompt appearing on the
>   thermostat screen.
>
> On the first connection the thermostat shows the pairing prompt: accept it
> within a few seconds. The bond is stored on the ESP32 and survives reboots.
>
> **If pairing already failed several times**, the BRC1H's Bluetooth stack
> stays jammed and will refuse even a correct configuration. See
> [If pairing has already failed several times](#if-pairing-has-already-failed-several-times)
> for the sequence that clears it — it applies here too.

### Optional entities

Add any of these under your `climate: - platform: madoka` block:

```yaml
    outdoor_temperature:
      name: "Outdoor Temperature"
    clean_filter:
      name: "Filter Alert"
    setback:
      name: "Setback"
    defrost:
      name: "Defrost"
    setback_heating_setpoint:
      name: "Setback heating"
    setback_cooling_setpoint:
      name: "Setback cooling"
    firmware_version:
      name: "Firmware"
    eye_brightness:
      name: "Display Brightness"
    reset_filter:
      name: "Reset Filter"
```

### Options

| Option | Default | Description |
|---|---|---|
| `dual_setpoint` | `false` | Advertise two setpoints (heating/cooling range) instead of one. |

The BRC1H can work with a single setpoint or with a heating/cooling **range**.
The HA integration (Option 1) switches between the two automatically, because
Home Assistant lets an entity change its supported features at runtime. ESPHome
cannot: climate traits are sent once, when the ESP32 lists its entities, so the
choice has to be made at build time.

Leave `dual_setpoint` unset (single setpoint) unless range mode is enabled on
the thermostat itself:

```yaml
climate:
  - platform: madoka
    name: "Living Room"
    ble_client_id: my_madoka
    dual_setpoint: true    # only if range mode is enabled on the BRC1H
```

In single mode the component writes the setpoint register matching the active
mode (heating in `heat`, cooling otherwise) and leaves the other one as the
thermostat last reported it — the same rule the HA integration follows.

> **Behaviour change**: the ESP32 entity used to advertise two setpoints
> unconditionally. After updating the external component, it exposes a single
> setpoint unless you add `dual_setpoint: true`.

### Entities exposed

Each thermostat creates:
- `climate.*` — thermostat (mode, setpoint, fan speed, current temperature)
- `sensor.*_outdoor_temperature` — outdoor temperature (optional)
- `binary_sensor.*_clean_filter` — filter alert (optional)
- `binary_sensor.*_setback` — on while the unit runs to hold the setback
  temperature; the climate entity stays `off` meanwhile (optional)
- `binary_sensor.*_defrost` — on while the indoor unit defrosts or hot-starts (optional)
- `number.*_setback_heating_setpoint`, `number.*_setback_cooling_setpoint` — setback temperatures (optional)
- `text_sensor.*_firmware_version` — firmware version (optional)
- `number.*_eye_brightness` — display LED brightness 0–19 (optional)
- `button.*_reset_filter` — reset filter timer (optional)

### Ventilation units (VAM / HRV) — `madoka_vam` platform

For a Daikin VAM (ventilation-only unit), use the dedicated **`madoka_vam`**
platform instead of `madoka`. It exposes **Off** / **Fan only** modes, a fan
speed (LOW/HIGH), a **preset** for the ventilation mode (*Auto*, *Heat
exchange*, *Bypass*) and the current temperature — a VAM has no
temperature setpoint.

A VAM reports its airflow on BLE function `0x0031` (argument `0x21`, with the
ventilation mode alongside in argument `0x20`), not on the `0x0050` function the
thermostat uses; see
[docs/reverse-engineering-vam.md](docs/reverse-engineering-vam.md#2-known-functions).

```yaml
external_components:
  - source:
      type: git
      url: https://github.com/dasimon135/daikin_madoka
      ref: v3.12.1       # replace with latest tag
      path: esphome/components
    components: [madoka_vam, madoka_base]

esp32_ble:
  io_capability: display_yes_no

esp32_ble_tracker:

ble_client:
  - mac_address: "AA:BB:CC:DD:EE:FF"
    id: vam_client
    on_disconnect:
      then:
        - delay: 10s
        - ble_client.connect: vam_client

climate:
  - platform: madoka_vam
    name: "Ventilation"
    ble_client_id: vam_client
    update_interval: 15s
    firmware_version:
      name: "Firmware"
    dump_raw: false        # set true to hex-log received BLE frames (reverse engineering)
```

Set `dump_raw: true` to hex-log every frame received from the controller, at
INFO level. A frame for a function the component does not decode is logged
even without it. Useful for mapping VAM-specific features. See [docs/reverse-engineering-vam.md](docs/reverse-engineering-vam.md).

### Pinning versions

Always pin to a specific release tag — never track `main` directly (main may contain work-in-progress changes):

```yaml
external_components:
  - source:
      type: git
      url: https://github.com/dasimon135/daikin_madoka
      ref: v3.12.1       # replace with latest tag
      path: esphome/components
    components: [madoka, madoka_base]
```

See [CHANGELOG.md](CHANGELOG.md) for available versions.

---

## Dashboard cards

### Madoka Card (bundled)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/madoka-card-dark.png">
  <img src="images/madoka-card.png" width="820"
       alt="Madoka Card: the full dial layout next to a stack of tile rows, the last one offline showing its Reconnect button">
</picture>

A dial-style card that mirrors the physical BRC1H — a glowing halo that follows
the mode, a setpoint arc, fan segments, an eye-brightness slider, a 12 h
temperature sparkline and filter/signal chips. It ships **inside the
integration** (no separate install) and registers itself automatically; pick
**Madoka Card** from the dashboard card picker and set it up in the visual
editor, or add it in YAML:

```yaml
type: custom:madoka-card
entity: climate.my_madoka
# sync_on_open: true     # request a refresh for this Madoka on opening
# layout: full           # full | compact | tile  (default: full)
# compact: true          # alias for layout: compact
# name: "Bedroom"        # override the title
# reconnect: auto        # auto | always | never  (default: auto)
# show_decimals: true    # ambient in tenths instead of whole degrees
# show_graph_times: true # clock times under the sparkline
# tile_tap: popup        # popup | more-info  (tile layout, default: popup)
```

**It works with any `climate` entity**, not only with a Madoka. The dial is
modelled on the BRC1H and that is what it looks best on, but nothing in the
card is specific to this integration: point it at any thermostat Home
Assistant exposes and it draws it. The two options above exist because of one
such user, driving a Daikin through an Airzone Aidoo.

`show_decimals` shows the ambient temperature in tenths, dropping a trailing
zero, so `23.9` stays `23.9` and a flat `25` stays `25`. Off by default,
because whole degrees are what the physical screen shows.

`show_graph_times` writes clock times under the sparkline: whole hours every
three hours, plus the newest reading with its minutes, in your locale's format.
Only the marks that exist are drawn, so four hours of recorded history never
claims twelve.

Three layouts: **full** (the dial with fan/brightness/graph), **compact**
(dial + controls + modes only) and **tile** — an ultra-compact row (a
mode-colored status dot + name + current→target + `−`/`+`) that lines up with
Home Assistant's tile cards in a dense grid.

**Reconnect on the spot**: when a thermostat drops off the air, the card
surfaces its **Reconnect** button right where you noticed the problem — as a
banner in the full/compact layouts, and in the tile layout in place of the
`−`/`+` pair (which is inert while the device is unreachable). It disappears
as soon as the link is back. Set `reconnect: always` to keep it visible at all
times, or `reconnect: never` to hide it.

The related entities (outdoor temperature, eye brightness, filter, signal,
reconnect button) are discovered automatically from the same device — you only
need the `climate.*` entity. It follows your Home Assistant theme and language (mode names use HA's
own climate translations). The signal chip appears once you enable the
disabled-by-default `sensor.*_signal_strength`.

#### Theming

The card renders inside a real `ha-card`, so it takes the card background,
radius, border and shadow from your theme like any other card. Its own colours
are CSS variables with the stock values as fallbacks — set any of them in a
theme YAML (without the leading dashes) to repaint the card:

| Variable | What it colours |
|---|---|
| `madoka-accent` | Focus rings, hover borders, chip tint (falls back to `primary-color`) |
| `madoka-pending` | Selected mode and fan speed while waiting for device confirmation |
| `madoka-mode-heat`, `-cool`, `-auto`, `-dry`, `-fan`, `-off` | The mode colour (dial halo, arc, mode button, graph); add `-2` for the second gradient stop |
| `madoka-face`, `madoka-face-2`, `madoka-bezel`, `madoka-face-edge` | The dial's "device face" |
| `madoka-screen-ink`, `madoka-dev-ink`, `madoka-dev-soft`, `madoka-dev-hairline` | Text and hairlines drawn on the dial |
| `madoka-range-low`, `madoka-range-high` | The two setpoints of a range |
| `madoka-warn`, `madoka-warn-2`, `madoka-warn-ink` | The reconnect button and the warning chip |
| `madoka-error`, `madoka-error-2` | A rejected reconnect, the error banner |
| `madoka-on-state` | Text painted over a mode or warning gradient |

```yaml
my-theme:
  madoka-mode-heat: "#E0784A"
  madoka-mode-cool: "#8FB8C8"
  madoka-face: "#1F1B19"
```

### Thermostat card

```yaml
type: thermostat
entity: climate.my_madoka
```

### Full entity card

```yaml
type: entities
entities:
  - entity: climate.my_madoka
  - entity: sensor.my_madoka_outdoor_temperature
  - entity: binary_sensor.my_madoka_clean_filter
  - entity: button.my_madoka_reset_filter
```

---

## Known limitations

Things that are expected behaviour rather than defects, and open gaps worth
knowing about before you open an issue. Connection and pairing problems have
their own walkthrough above — see [When a thermostat stops connecting](#when-a-thermostat-stops-connecting).

### Temperature limits

When the setpoint range is disabled (`range_enabled = 0`), Home Assistant
uses **16–32 °C** for both the slider and temperature commands. Madoka can
still report saved limits such as 20–24 °C. These values stay on the
controller and take effect again when you enable the range.

With the range enabled, the slider follows the heating or cooling limits for
the current mode. In Auto, each target has its own limits and the pair must
respect the minimum gap. After changing the setting in Madoka Assistant,
allow a full poll to refresh the limits in Home Assistant.

If the wall controller accepts a wider range, compare the same operating mode
after a full poll. Check the climate entity's `min_temp` and `max_temp` in
Home Assistant, then look at `devices.device_0.status.set_point` in the
integration diagnostics for the affected device. Check `range_enabled`,
`min_differential`, `cooling_lowerlimit`, `cooling_upperlimit`,
`heating_lowerlimit` and `heating_upperlimit`. Share just those six values
and the mode when reporting a discrepancy.

### Only the European BRC1H is validated

Everything here is confirmed against a BRC1H. Other regional variants are **not
verified**, and at least one of them cannot be supported over Bluetooth at all.

On a **BRC1H71 (North America)** the Bluetooth link connects and pairs normally,
state reads come back wrong and commands have no effect — and that is not a gap
in this integration. The BLE protocol that controller exposes is the one used by
Daikin's *Quick Set* commissioning app, and it contains no runtime HVAC commands:
power, mode, setpoints and fan speed are exchanged with the indoor unit over the
wired **P1P2** bus instead. This was established from the controller's own
firmware, command whitelist included, in
[#62](https://github.com/dasimon135/daikin_madoka/issues/62).

There is therefore nothing this integration can add for a BRC1H71 over
Bluetooth. Driving one from Home Assistant means being on the P1P2 bus, with
hardware acting as an auxiliary controller — a different project from this one.

The **BRC1HHDAK**, the Madoka fitted with Altherma 3 heat pumps, is reported by
an owner to use Bluetooth for firmware updates only, which leaves nothing to
control from Home Assistant
([#187](https://github.com/dasimon135/daikin_madoka/issues/187)). This has not
been verified on that hardware here.

If you have a variant that is not a plain BRC1H, say so in your report and
include the exact model marking. Do not assume a fix that worked on a BRC1H
transfers.

### An unattended reconnect can pick a proxy that holds no bond

The bond is stored **per proxy**. Home Assistant's Bluetooth stack
(`habluetooth`) chooses the connection path by signal strength, and that choice
overrides the integration's preference for a proxy that is actually bonded. A
reconnect happening while nobody is around can therefore land on an unbonded
proxy, start a real pairing exchange, and wait for a confirmation on the
thermostat's screen that never comes.

The practical answer is the one in [Requirements](#requirements): give **every**
proxy that can reach the thermostat the pairing YAML, and accept its one-time
prompt. `sensor.*_connection_status` shows `needs_pairing` when this is what
happened.

Tracked in [#58](https://github.com/dasimon135/daikin_madoka/issues/58). The
bookkeeping half of this was fixed in v3.9.0; the routing policy is still open.

### State is polled, not pushed

The integration reads the thermostat on a timer (default **300 s**, configurable
in the **Configure** dialog). A change made at the thermostat itself, or by
another remote, appears in Home Assistant at the next poll — not immediately.
Up to one poll interval of staleness is normal and is not a bug.

Shortening the interval means more Bluetooth traffic and more chances to collide
with another connection.

### Some settings are locked by the unit, not by this integration

The BRC1H acknowledges frames it does not apply. A write that appears to do
nothing has therefore always got two possible readings: the command was wrong,
or the controller declined it. The acknowledgement alone never tells them
apart.

One case is confirmed. On **firmware 01.10.03**, the LED ring intensity and the
screen brightness cannot be changed at all: the official Daikin app moves the
same sliders with no effect either, and the controller's own installer menu
shows both entries crossed out
([#76](https://github.com/dasimon135/daikin_madoka/issues/76)). Screen contrast
still responds on that firmware. There is nothing to fix here — the write is
sent, and the unit refuses it.

**The interface cannot tell you whether a setting took effect.** After every
write this integration re-reads the controller rather than trusting the
acknowledgement, so the entity shows what the controller *reports*. A unit that
stores a value in its register without acting on it reports that value back,
and the entity keeps showing it. Judge these settings by the hardware, not by
Home Assistant.

Note also that the LED intensity is exposed on the protocol's own **0-19**
scale, while the Daikin app presents 0-100. The two numbers describe the same
setting and will not match.

### Protocol-level behaviour lives upstream

This repository handles the Home Assistant side: entities, discovery, options,
connection management. The Bluetooth protocol itself — GATT characteristics,
command and response encoding, the pairing handshake — is implemented in
[pymadoka](https://github.com/dasimon135/pymadoka), shipped as `pymadoka-ng` and
pinned in `manifest.json`.

A bug in how a command is encoded, or in how the thermostat's answer is parsed,
belongs there rather than here. Report it here anyway if you are unsure — it
gets routed — but include a debug log with **both** loggers enabled:

```yaml
logger:
  default: warning
  logs:
    custom_components.daikin_madoka: debug
    pymadoka: debug
```

Without `pymadoka: debug` the log says almost nothing about the Bluetooth
exchange itself.

---

## Support

Open an issue here for anything about this integration — a bug, a question, or a
feature request. Forum threads are for general discussion and user-to-user help;
nothing raised there is tracked, and it can be lost. An issue cannot.

Before you open one, read [Known limitations](#known-limitations). A good share
of reported problems are documented behaviour rather than defects.

To get a useful answer on the first exchange, include:

- your Home Assistant version and the version of this integration;
- the thermostat model, and how you reach it — a local Bluetooth adapter or an
  ESPHome proxy, and which board;
- the diagnostics download (device page → **⋮** → *Download diagnostics*);
- a debug log, plus what you did, what you expected, and what happened instead.
  Enable **both** loggers — see
  [Protocol-level behaviour lives upstream](#protocol-level-behaviour-lives-upstream).

### Staying informed

Watch [fork releases](https://github.com/OMendozaG/home-asistant-daikin_madoka/releases)
for testing builds. Report preview issues to this fork. Review the
[upstream sync procedure](docs/maintenance.md) before contributing.

---

## Credits

Forked from [Daikin Madoka by @dasimon135 and contributors](https://github.com/dasimon135/daikin_madoka),
including @andreaippo. The Bluetooth protocol comes from
[pymadoka-ng](https://pypi.org/project/pymadoka-ng/). Original MIT license retained.

Based on the original work by [@mduran80](https://github.com/mduran80/daikin_madoka).  
ESPHome madoka component adapted from [Petapton/esphome](https://github.com/Petapton/esphome).
