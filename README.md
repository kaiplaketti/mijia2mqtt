# Mijia2MQTT Bridge

A Python bridge that connects Xiaomi Mijia BLE thermometer/hygrometer broadcasts to MQTT for [Home Assistant](https://www.home-assistant.io/), [Domoticz](https://www.domoticz.com/), and other systems that can read MQTT.

## What This Does

Mijia2MQTT is a bridge that:

- Scans local BLE advertisements from Xiaomi Mijia thermometer devices
- Normalizes temperature, humidity, battery and signal values
- Publishes sensor state and availability to MQTT topics (suitable for Domoticz, Node-RED, or any JSON-over-MQTT consumer)
- Optionally publishes [Home Assistant MQTT Discovery](https://www.home-assistant.io/integrations/mqtt/) config topics for auto-created entities
- Supports logging-only mode when MQTT configuration is not provided

## Supported Devices

Current target:

- Xiaomi Mijia LCD Bluetooth Thermometer/Hygrometer family (MiBeacon frames)

## Requirements

Before running Mijia2MQTT, install and configure:

### 1) MQTT Broker (optional but recommended)

If MQTT is configured, readings are published to broker topics.

- Mosquitto example install (Raspberry Pi):
  - `sudo apt-get install mosquitto mosquitto-clients`

If MQTT is not configured, the app still runs in local logging mode.

### 2) Bluetooth Stack

- Raspberry Pi OS / Linux with BlueZ
- Bluetooth adapter available (`hci0`)

Install dependencies:

```bash
sudo apt update
sudo apt install -y bluetooth bluez python3-venv libglib2.0-dev
```

### 3) Python Runtime

- Python 3.10 or later

## Installation

1. Clone or copy this project
2. Create and activate virtual environment
3. Install dependencies
4. Create `.env` from example

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

## Running the Bridge

### Option A: Logging-only mode

Leave `MQTT_HOST` empty in `.env`.

```bash
python mijia2mqtt.py -v
```

### Option B: MQTT mode

Set `MQTT_HOST` (and optional credentials) in `.env`.

```bash
python mijia2mqtt.py -v
```

You can also run the main module directly:

```bash
python main.py -v
```

## MQTT Topics

### Publishing (Bridge to MQTT)

- **State and availability** (use these with Domoticz MQTT hardware, or any subscriber):
  - `home/mijia/<device_id>/state` — JSON, retained
  - `home/mijia/<device_id>/availability` — `online` / `offline`, retained
- **Home Assistant MQTT Discovery** (optional; not used by Domoticz out of the box):
  - `homeassistant/sensor/<node_id>/<device_id>_temperature/config`
  - `homeassistant/sensor/<node_id>/<device_id>_humidity/config`
  - `homeassistant/sensor/<node_id>/<device_id>_battery/config` (when battery is available)

## Configuration

Main environment variables in `.env`:

- **`MQTT_HOST`:** If **Mosquitto** (or another broker) runs on the **same computer** as the bridge, set `localhost`. Use the broker’s IP or hostname only when MQTT is on **another** machine (for example a Home Assistant or NAS).

```yaml
MQTT_HOST=localhost
MQTT_PORT=1883
MQTT_USERNAME=
MQTT_PASSWORD=
MQTT_TOPIC_PREFIX=home/mijia
MQTT_DISCOVERY_PREFIX=homeassistant
MQTT_NODE_ID=mijia_ble_bridge
MQTT_ENABLE_DISCOVERY=true
MIJIA_VERBOSE=false
MIJIA_SCAN_INTERVAL_SECONDS=2.0
# MIJIA_BLE_NAME_PREFIX=ATC_
```

- **`MIJIA_BLE_NAME_PREFIX`:** If set, the bridge only handles advertisements where the **Complete Local Name** starts with this string (case-sensitive). Use this to limit processing to a named device (for example a custom firmware name like `ATC_…`). If the name is missing from a given packet, that packet is skipped while the filter is on—clear the variable to accept all devices again. CLI: `--ble-name-prefix PREFIX`.

## Home Assistant and Domoticz

- **Home Assistant:** Enable the MQTT integration and point it at the same broker. With discovery left on (`MQTT_ENABLE_DISCOVERY=true`), entities are created from the `homeassistant/.../config` topics. You can set `MQTT_DISCOVERY_PREFIX` if your setup expects a different discovery root.

- **Domoticz:** Add your broker under **Setup → Hardware → MQTT Client Gateway** (or equivalent). Subscribe devices to the **state** topics above and map JSON fields (`temperature_c`, `humidity_pct`, `battery_pct`, etc.); discovery topics are Home Assistant–specific, so in Domoticz you typically define sensors manually or use a small script, not the discovery feed.

- **Other stacks:** The retained JSON on `.../state` is easy to parse from Node-RED, openHAB, or custom subscribers.

Discovery note when used with `matter2mqtt`: Mijia publishes availability as `online` / `offline`, while Matter2MQTT publishes `true` / `false` for `matter/.../available`.

### Debugging: sensor not showing up

1. `journalctl -u mijia2mqtt -f` and look for `device=…` lines.
2. If there are **no** Xiaomi lines at all, the radio may not be seeing the sensor (distance, another Bluetooth chip, or sensor asleep — press device to wake if needed).
3. **Debug is off by default.** Set **`MIJIA_DEBUG_BLE=true`** in **`.env`** in the Mijia install directory (or run with **`--debug-ble`**), then **`sudo systemctl restart mijia2mqtt`**. On start you should see: **`mijia-debug: logging drops for …`**. If that line is missing, debug is not enabled (wrong `.env` path, typo, or service not restarted). **`MIJIA_VERBOSE` does not turn on BLE hex** — only `MIJIA_DEBUG_BLE` (or the CLI flag) does. **`mijia-debug …` lines (with full hex) appear only for packets the bridge could not turn into a reading** (max about once per 3 seconds per device address): Xiaomi **0xFE95** drops, or **0x181A** that fails the cleartext ATC parse (e.g. BTHome). When parsing **succeeds**, you get normal `device=…` / MQTT lines **without** a raw hex dump. For RF-level capture use **`btmon`** or a sniffer. Disable with `MIJIA_DEBUG_BLE=false` once finished.

4. **Stock LYWSD03 / encrypted MiBeacon (Passive BLE monitor style):** add each device’s **16-byte bind key** (32 hex characters) from Home Assistant or [Telink / dumping tools](https://github.com/custom-components/ble_monitor) as:
   `MIJIA_BIND_KEYS=a4c13c3c1bf:YOUR32HEXKEY`  
   Multiple devices: `mac:key;mac2:key2`  
   Parsing matches the **AES-CCM** layout used by [ble_monitor’s xiaomi parser](https://github.com/custom-components/ble_monitor/blob/master/custom_components/ble_monitor/ble_parser/xiaomi.py). You need a **pycryptodomex** install (included in `requirements.txt`).

5. **ATC / pvvx custom firmware** often broadcasts **Service Data 0x181A** (cleartext). Those frames are supported without a bind key. **BTHome** is not implemented in this bridge; use the firmware’s **Custom** (0x181A) advertisement for passive parsing here.

## Custom firmware: install or update (LYWSD03 / compatible)

This bridge can read **cleartext** **0x181A** advertisements from [**pvvx/ATC_MiThermometer**](https://github.com/pvvx/ATC_MiThermometer) (and similar) custom firmware, without a **bind key**. Stock Xiaomi firmware is often **encrypted** in radio advertisements; custom firmware is the usual way to get simple, passively scannable data.

### Flash or update the firmware

1. **Hardware:** Xiaomi Mijia **LYWSD03MMC** (or a model explicitly supported in the pvvx repo). You need a **USB ↔ UART (3.3 V)** adapter for the first flash in most cases, or use a workflow described in the repo (some setups use a Pi or ESP as flasher).
2. **Web flasher (common):** open **[TelinkMiFlasher](https://pvvx.github.io/ATC_MiThermometer/TelinkMiFlasher.html)** in **Chrome** or **Edge** (Web Bluetooth). Connect the thermometer, **read** the current firmware, then select the current **`ATC_*.bin`** from [Releases](https://github.com/pvvx/ATC_MiThermometer/releases) and **write** / install. To **update** later, repeat: connect, read, flash the new `ATC_*.bin`.
3. **After flashing:** in the flasher’s **config** (or the device’s UART AT commands, depending on your build), set **advertising** to a mode that sends **0x181A** cleartext — e.g. **Custom** (ATC) advertising with the **16-bit 0x181A** (Environmental Sensing) service data, **not** BTHome-only, if you rely on *this* bridge. See the repo wiki and “Advertising” / “Format” options for your build.
4. **Mijia2MQTT** then picks up `device=…` lines from the **0x181A** parser in `mijia_mibeacon.py`; no `MIJIA_BIND_KEYS` required for that path.

> **Risks:** Flashing can brick the device if wiring or procedure is wrong. Keep stock firmware or use the vendor recovery flow described in the pvvx project if you need to roll back.

## Troubleshooting

- No BLE devices:
  - Check adapter exists (`bluetoothctl list`, `hciconfig`)
  - If logs say Bluetooth is off: `rfkill list` / `sudo rfkill unblock bluetooth` and `bluetoothctl power on`
  - The bundled systemd unit runs `rfkill unblock bluetooth` before start; reinstall the unit or copy `deploy/systemd/mijia2mqtt.service` if you use systemd
  - Ensure `bluetooth.service` is active
  - Verify `/boot/config.txt` does not disable Bluetooth
- MQTT down but you need sensor logs:
  - The bridge **starts scanning even when the broker is slow or unreachable**; MQTT connects in the background. Readings still appear in the log; they publish to MQTT when the connection succeeds
- Values look invalid:
  - Ensure device is a supported Mijia thermometer model
  - Keep sensors close to Pi for stable RSSI
- No MQTT updates:
  - Validate broker host/credentials
  - Run with `-v` and inspect logs

## Project Structure

- `mijia2mqtt.py` — entry script (imports `main.run`)
- `main.py` — argparse, logging, asyncio entry
- `ble_scanner.py` — BLE scanning, MiBeacon, bind-key decrypt, and 0x181A (ATC) parsing
- `mijia_mibeacon.py` — MiBeacon TLV, AES-CCM (ble_monitor–compatible), ATC / pvvx 0x181A helper
- `bridge.py` — runtime orchestration
- `mqtt_client.py` — MQTT publishing
- `home_assistant.py` — Home Assistant–compatible MQTT discovery payloads (state/availability are generic MQTT)
- `config.py`, `models.py` — configuration and sensor data model
- `requirements.txt` — Python dependencies
- `scripts/deploy-both-pi.sh` — copy this project and sibling `matter2mqtt` to a host, create venvs, install **systemd** units for automatic start
- `deploy/systemd/*.service` — reference unit templates (the deploy script generates paths for your user and host)

## Tests

```bash
pip install pytest
pytest
```

## Deploy to a Pi (Mijia + matter2mqtt, systemd)

On your dev machine, put **Mijia** and **matter2mqtt** side by side (e.g. `~/projects/Mijia` and `~/projects/matter2mqtt`). Use SSH keys so `rsync` and `ssh` to the host do not need a password, and so the deploy user (default **`kai`**) can run `sudo` for `systemctl` (passwordless sudo for install, or enter the password when the script runs).

```bash
cd /path/to/Mijia
# default: DEPLOY_HOST=10.0.1.132 DEPLOY_USER=kai
./scripts/deploy-both-pi.sh
```

The script will:

- Rsync Mijia to `/home/kai/mijia` and matter2mqtt to `/home/kai/matter2mqtt` on the target
- Create each project’s `.venv` and `pip install -r requirements.txt`
- Copy `.env.example` → `.env` and `matter2mqtt.yaml.example` → `matter2mqtt.yaml` if missing (edit for MQTT and Matter server URL)
- Install and **enable** `mijia2mqtt.service` and `matter2mqtt.service` so both **start on boot** and restart on failure

Useful on the Pi:

```bash
sudo systemctl status mijia2mqtt matter2mqtt
journalctl -u mijia2mqtt -u matter2mqtt -f
```

Matter2MQTT needs **Mosquitto** (or another broker) and usually **python-matter-server** on `ws://…:5580` — start those the same way (systemd or Docker) or adjust `After=` in the unit if you colocate them.

## License

This project is released under the [MIT License](LICENSE).
