from __future__ import annotations

import asyncio
import logging
import struct
import time
from collections.abc import Callable

from bleak import BleakScanner

from mijia_mibeacon import (
    has_atc_181a_service_data,
    has_bthome_fcd2_service_data,
    try_mibeacon_decrypt,
    try_parse_atc_181a,
    try_parse_bthome_fcd2,
)
from models import SensorReading

LOGGER = logging.getLogger(__name__)

XIAOMI_COMPANY_ID = 0xFE95
XIAOMI_SERVICE_UUID = "0000fe95-0000-1000-8000-00805f9b34fb"

MI_TEMP_MIN_C = -40.0
MI_TEMP_MAX_C = 85.0
MI_HUMIDITY_MIN_PCT = 0.0
MI_HUMIDITY_MAX_PCT = 100.0
MI_BATTERY_MIN_PCT = 0
MI_BATTERY_MAX_PCT = 100

# BlueZ / Bleak expose parsed AD elements, not a single 31-byte on-air block; this logs all of that.
_MAX_PLATFORM_DATA_REPR = 2000


def format_parsed_advertisement_for_log(advertisement_data) -> str:  # noqa: ANN001
    """Full hex of every manufacturer and service data payload Bleak provides, plus metadata."""
    parts: list[str] = []
    name = getattr(advertisement_data, "local_name", None)
    if name is not None and name != "":
        parts.append(f"name={name!r}")
    rssi = getattr(advertisement_data, "rssi", None)
    if rssi is not None:
        parts.append(f"rssi={rssi}")
    tx = getattr(advertisement_data, "tx_power", None)
    if tx is not None:
        parts.append(f"tx_power={tx}")

    mdata = getattr(advertisement_data, "manufacturer_data", None) or {}
    for cid in sorted(mdata.keys()):
        raw = mdata[cid]
        parts.append(f"mfg[{cid:#06x}]={raw.hex()}")

    sdata = getattr(advertisement_data, "service_data", None) or {}
    for suuid, raw in sdata.items():
        parts.append(f"svc[{suuid}]={raw.hex()}")

    suids = getattr(advertisement_data, "service_uuids", None) or []
    if suids:
        parts.append(f"service_uuids={list(suids)}")

    pdat = getattr(advertisement_data, "platform_data", None)
    if pdat is not None and pdat != ():
        s = repr(pdat)
        if len(s) > _MAX_PLATFORM_DATA_REPR:
            s = s[: _MAX_PLATFORM_DATA_REPR] + "…(truncated)"
        parts.append(f"platform_data={s}")
    return " | ".join(parts)


def _sanitize_device_id(address: str) -> str:
    return address.lower().replace(":", "")


def _is_valid_reading(temperature: float | None, humidity: float | None, battery: int | None) -> bool:
    if temperature is not None and not (MI_TEMP_MIN_C <= temperature <= MI_TEMP_MAX_C):
        return False
    if humidity is not None and not (MI_HUMIDITY_MIN_PCT <= humidity <= MI_HUMIDITY_MAX_PCT):
        return False
    if battery is not None and not (MI_BATTERY_MIN_PCT <= battery <= MI_BATTERY_MAX_PCT):
        return False
    return temperature is not None or humidity is not None or battery is not None


def _parse_mibeacon_object(object_type: int, object_data: bytes) -> tuple[float | None, float | None, int | None]:
    temp: float | None = None
    humidity: float | None = None
    battery: int | None = None

    # 0x1004 temp in 0.1C signed
    if object_type == 0x1004 and len(object_data) >= 2:
        temp = struct.unpack_from("<h", object_data, 0)[0] / 10.0
    # 0x1006 humidity in 0.1%
    elif object_type == 0x1006 and len(object_data) >= 2:
        humidity = struct.unpack_from("<H", object_data, 0)[0] / 10.0
    # 0x100A battery %
    elif object_type == 0x100A and len(object_data) >= 1:
        battery = int(object_data[0])
    # 0x0D combined temp/humidity in 0.1 units
    elif object_type == 0x100D and len(object_data) >= 4:
        temp = struct.unpack_from("<h", object_data, 0)[0] / 10.0
        humidity = struct.unpack_from("<H", object_data, 2)[0] / 10.0

    return temp, humidity, battery


def _from_mibeacon_payload(payload: bytes) -> tuple[float | None, float | None, int | None]:
    if len(payload) < 5:
        return None, None, None

    frame_ctrl = int.from_bytes(payload[0:2], "little")
    has_mac = bool(frame_ctrl & 0x0010)
    has_capability = bool(frame_ctrl & 0x0020)
    has_object_data = bool(frame_ctrl & 0x0040)
    is_encrypted = bool(frame_ctrl & 0x0008)

    if is_encrypted or not has_object_data:
        return None, None, None

    # Base header: frame_ctrl(2), product_id(2), frame_counter(1)
    offset = 5
    if has_mac:
        offset += 6
    if has_capability:
        offset += 1
    if offset >= len(payload):
        return None, None, None
    temp: float | None = None
    humidity: float | None = None
    battery: int | None = None

    while offset + 3 <= len(payload):
        object_type = int.from_bytes(payload[offset : offset + 2], "little")
        size = payload[offset + 2]
        offset += 3
        if offset + size > len(payload):
            break
        chunk = payload[offset : offset + size]
        offset += size
        t, h, b = _parse_mibeacon_object(object_type, chunk)
        if t is not None:
            temp = t
        if h is not None:
            humidity = h
        if b is not None:
            battery = b

    return temp, humidity, battery


def _merge_sensors(
    manufacturer_data: dict[int, bytes],
    service_data: dict[str, bytes],
    address: str,
    bind_keys: dict[bytes, bytes],
) -> tuple[float | None, float | None, int | None]:
    temperature: float | None = None
    humidity: float | None = None
    battery: int | None = None

    def _apply(t: float | None, h: float | None, b: int | None) -> None:
        nonlocal temperature, humidity, battery
        if t is not None:
            temperature = t
        if h is not None:
            humidity = h
        if b is not None:
            battery = b

    xiaomi_service_payload = service_data.get(XIAOMI_SERVICE_UUID)
    if xiaomi_service_payload:
        t, h, b = _from_mibeacon_payload(xiaomi_service_payload)
        _apply(t, h, b)

    xiaomi_payload = manufacturer_data.get(XIAOMI_COMPANY_ID)
    if xiaomi_payload:
        t, h, b = _from_mibeacon_payload(xiaomi_payload)
        _apply(t, h, b)

    if bind_keys:
        macb = bytes.fromhex(_sanitize_device_id(address))
        for raw in (xiaomi_service_payload, xiaomi_payload):
            if not raw:
                continue
            got = try_mibeacon_decrypt(raw, macb, bind_keys)
            if got is not None:
                _apply(*got)

    atc = try_parse_atc_181a(service_data)
    if atc is not None:
        t2, h2, b2 = atc
        _apply(t2, h2, b2)

    bth = try_parse_bthome_fcd2(service_data)
    if bth is not None:
        t3, h3, b3 = bth
        _apply(t3, h3, b3)

    return temperature, humidity, battery


def explain_mijia_reject(
    manufacturer_data: dict[int, bytes],
    service_data: dict[str, bytes],
    address: str,
    bind_keys: dict[bytes, bytes] | None = None,
) -> str | None:
    """If this looks like Xiaomi MiBeacon (0xFE95) but we will not produce a reading, return why."""
    mfg = manufacturer_data.get(XIAOMI_COMPANY_ID)
    svc = service_data.get(XIAOMI_SERVICE_UUID)
    if mfg is None and svc is None:
        return None
    t, h, b = _merge_sensors(
        manufacturer_data, service_data, address, bind_keys or {}
    )
    if _is_valid_reading(t, h, b):
        return None
    notes: list[str] = []
    for label, raw in (("mfg", mfg), ("service_uuid", svc)):
        if raw is None or len(raw) < 2:
            if raw is not None and len(raw) < 2:
                notes.append(f"{label}: len={len(raw)}")
            continue
        fc = int.from_bytes(raw[0:2], "little")
        if fc & 0x0008 and not (bind_keys or {}).get(
            bytes.fromhex(_sanitize_device_id(address))
        ):
            notes.append(
                f"{label}: encrypted MiBeacon — add 16-byte bind key in MIJIA_BIND_KEYS (see README)"
            )
        elif fc & 0x0008:
            notes.append(f"{label}: encrypted MiBeacon (bind key present but decode failed)")
        elif not (fc & 0x0040) and not (fc & 0x0008):
            notes.append(
                f"{label}: has_object_data clear — often bind/beacon only, not full sensor frame"
            )
    if t is None and h is None and b is None and not any(
        "encrypted" in n for n in notes
    ):
        notes.append("no temperature/humidity/battery subrecords parsed (unknown object types?)")
    if not _is_valid_reading(t, h, b) and (t is not None or h is not None or b is not None):
        notes.append(
            f"values failed range check: t={t!r} h={h!r} b={b!r} "
            f"(valid temp -40..85C, hum 0..100, bat 0..100)"
        )
    if not notes:
        notes.append("no decoded metrics")
    return " | ".join(notes)


def parse_advertisement(
    *,
    address: str,
    rssi: int,
    manufacturer_data: dict[int, bytes],
    service_data: dict[str, bytes],
    bind_keys: dict[bytes, bytes] | None = None,
) -> SensorReading | None:
    temperature, humidity, battery = _merge_sensors(
        manufacturer_data, service_data, address, bind_keys or {}
    )

    if not _is_valid_reading(temperature, humidity, battery):
        return None

    return SensorReading.now(
        device_id=_sanitize_device_id(address),
        temperature_c=temperature,
        humidity_pct=humidity,
        battery_pct=battery,
        rssi=rssi,
    )


class MijiaBleScanner:
    def __init__(
        self,
        on_reading: Callable[[SensorReading], None],
        *,
        debug_ble: bool = False,
        bind_keys: dict[bytes, bytes] | None = None,
        ble_name_prefix: str | None = None,
    ) -> None:
        self._on_reading = on_reading
        self._debug_ble = debug_ble
        self._bind_keys = bind_keys or {}
        self._ble_name_prefix = ble_name_prefix
        self._scanner: BleakScanner | None = None
        self._running = False
        self._last_debug: dict[str, float] = {}
        self._debug_log_interval = 3.0

    async def start(self) -> None:
        if self._running:
            return
        self._scanner = BleakScanner(detection_callback=self._detection_callback)
        await self._scanner.start()
        self._running = True
        LOGGER.info("BLE scanner started")
        if self._ble_name_prefix:
            LOGGER.info("BLE name filter: only devices with local name starting with %r", self._ble_name_prefix)
        if self._debug_ble:
            LOGGER.info(
                "mijia-debug: logging drops for Xiaomi 0xFE95, ATC 0x181A, and BTHome 0xFCD2 "
                "(set MIJIA_DEBUG_BLE=0 to disable). If you never see 'mijia-debug' lines, enable debug in .env and restart."
            )

    async def stop(self) -> None:
        if self._scanner and self._running:
            await self._scanner.stop()
            self._running = False
            LOGGER.info("BLE scanner stopped")

    async def wait(self, interval_seconds: float) -> None:
        await asyncio.sleep(interval_seconds)

    def _detection_callback(self, device, advertisement_data) -> None:  # noqa: ANN001
        if self._ble_name_prefix:
            local_name = getattr(advertisement_data, "local_name", None) or ""
            if not local_name.startswith(self._ble_name_prefix):
                return
        mdata = advertisement_data.manufacturer_data or {}
        sdata = advertisement_data.service_data or {}
        reading = parse_advertisement(
            address=device.address,
            rssi=advertisement_data.rssi,
            manufacturer_data=mdata,
            service_data=sdata,
            bind_keys=self._bind_keys,
        )
        if reading is not None:
            self._on_reading(reading)
            return
        if not self._debug_ble:
            return
        mfg = mdata.get(XIAOMI_COMPANY_ID)
        svc = sdata.get(XIAOMI_SERVICE_UUID)
        has_xiaomi = mfg is not None or svc is not None
        has_181a = has_atc_181a_service_data(sdata)
        has_bthome = has_bthome_fcd2_service_data(sdata)
        if not has_xiaomi and not has_181a and not has_bthome:
            return
        now = time.monotonic()
        addr = device.address
        last = self._last_debug.get(addr, 0.0)
        if now - last < self._debug_log_interval:
            return
        self._last_debug[addr] = now
        if has_xiaomi:
            reason = (
                explain_mijia_reject(mdata, sdata, device.address, self._bind_keys)
                or "dropped (unknown)"
            )
        else:
            if has_181a:
                reason = (
                    "0x181A service data present but not a valid cleartext ATC frame "
                    "(other format or out of range)"
                )
            else:
                reason = (
                    "0xFCD2 BTHome service data present but no decodable "
                    "temperature/humidity/battery objects found"
                )
        adv_dump = format_parsed_advertisement_for_log(advertisement_data)
        LOGGER.info(
            "mijia-debug addr=%s: %s | %s",
            addr,
            reason,
            adv_dump,
        )
