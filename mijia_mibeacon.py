"""
Xiaomi MiBeacon helpers: TLV parsing, AES-CCM decryption (same layout as
Passive BLE monitor / home-assistant-ble) and pvvx/atc 0x181A advertisements.

References:
https://github.com/custom-components/ble_monitor/blob/master/custom_components/ble_monitor/ble_parser/xiaomi.py
https://atc1441.github.io/ATC_MiThermometer/ (0x181A custom format)
"""
from __future__ import annotations

import logging
import struct
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    pass

try:
    from Cryptodome.Cipher import AES
except ImportError:
    AES = None

LOGGER = logging.getLogger(__name__)

# Re-use same type ids as ble_scanner
def _parse_mibeacon_object(
    object_type: int, object_data: bytes
) -> tuple[float | None, float | None, int | None]:
    temp: float | None = None
    humidity: float | None = None
    battery: int | None = None
    if object_type == 0x1004 and len(object_data) >= 2:
        temp = struct.unpack_from("<h", object_data, 0)[0] / 10.0
    elif object_type == 0x1006 and len(object_data) >= 2:
        humidity = struct.unpack_from("<H", object_data, 0)[0] / 10.0
    elif object_type == 0x100A and len(object_data) >= 1:
        battery = int(object_data[0])
    elif object_type == 0x100D and len(object_data) >= 4:
        temp = struct.unpack_from("<h", object_data, 0)[0] / 10.0
        humidity = struct.unpack_from("<H", object_data, 2)[0] / 10.0
    return temp, humidity, battery


def parse_mibeacon_object_tlv(object_section: bytes) -> tuple[float | None, float | None, int | None]:
    """Parse combined temperature / humidity / battery from a MiBeacon object TLV blob."""
    temp: float | None = None
    humidity: float | None = None
    battery: int | None = None
    offset = 0
    while offset + 3 <= len(object_section):
        object_type = int.from_bytes(object_section[offset : offset + 2], "little")
        size = object_section[offset + 2]
        offset += 3
        if offset + size > len(object_section):
            break
        chunk = object_section[offset : offset + size]
        offset += size
        t, h, b = _parse_mibeacon_object(object_type, chunk)
        if t is not None:
            temp = t
        if h is not None:
            humidity = h
        if b is not None:
            battery = b
    return temp, humidity, battery


def mibeacon_header_offset(payload: bytes) -> int | None:
    """Length of the MiBeacon header; object data or ciphertext starts at this index."""
    if len(payload) < 5:
        return None
    frame_ctrl = int.from_bytes(payload[0:2], "little")
    has_mac = bool(frame_ctrl & 0x0010)
    has_capability = bool(frame_ctrl & 0x0020)
    offset = 5
    if has_mac:
        offset += 6
    if has_capability:
        offset += 1
        if offset > len(payload):
            return None
    if offset > len(payload):
        return None
    return offset


def decrypt_mibeacon_v4_v5(data: bytes, i: int, mac: bytes, key: bytes) -> bytes | None:
    if AES is None or len(data) < i + 9 or len(key) != 16:
        return None
    nonce = b"".join([mac[::-1], data[6:9], data[-7:-4]])
    aad = b"\x11"
    token = data[-4:]
    cipherpayload = data[i:-7]
    cipher = AES.new(key, AES.MODE_CCM, nonce=nonce, mac_len=4)
    cipher.update(aad)
    try:
        return cipher.decrypt_and_verify(cipherpayload, token)
    except (ValueError, TypeError) as e:
        LOGGER.debug("v4/v5 MiBeacon decrypt failed: %s", e)
        return None


def try_mibeacon_decrypt(
    payload: bytes,
    mac: bytes,
    bind_keys: dict[bytes, bytes],
) -> tuple[float | None, float | None, int | None] | None:
    """
    Encrypted MiBeacon (v4/v5 style AES-CCM) with a 16-byte bind key from Mi Home
    (see Home Assistant / Passive BLE monitor). 32-hex = 16 bytes.
    """
    if AES is None or len(payload) < 5:
        return None
    key = bind_keys.get(mac)
    if not key or len(key) != 16:
        return None

    frame_ctrl = int.from_bytes(payload[0:2], "little")
    if not (frame_ctrl & 0x0008):
        return None

    i = mibeacon_header_offset(payload)
    if i is None or len(payload) < i + 9:
        return None

    dec = decrypt_mibeacon_v4_v5(payload, i, mac, key)
    if not dec:
        return None
    return parse_mibeacon_object_tlv(dec)


def _uuid_has_181a(u: str) -> bool:
    u = u.lower()
    return "181a" in u and "fe95" not in u


def has_atc_181a_service_data(service_data: dict[str, bytes]) -> bool:
    """True if the ad includes 0x181A (Environmental Sensing) service data, not the Xiaomi 0xFE95 UUID."""
    for u, blob in service_data.items():
        if _uuid_has_181a(u) and len(blob) >= 1:
            return True
    return False


def has_bthome_fcd2_service_data(service_data: dict[str, bytes]) -> bool:
    """True if Service Data includes BTHome UUID 0xFCD2."""
    for u, blob in service_data.items():
        lu = u.lower()
        if "fcd2" in lu and "fe95" not in lu and len(blob) >= 1:
            return True
    return False


def try_parse_bthome_fcd2(service_data: dict[str, bytes]) -> tuple[float | None, float | None, int | None] | None:
    """
    Parse BTHome v2 Service Data (UUID 0xFCD2) for common fields:
    - 0x01 battery (u8, %)
    - 0x02 temperature (s16, 0.01 C)
    - 0x03 humidity (u16, 0.01 %)
    """
    data: bytes | None = None
    for u, blob in service_data.items():
        lu = u.lower()
        if "fcd2" in lu and "fe95" not in lu and len(blob) >= 2:
            data = blob
            break
    if data is None:
        return None

    devinfo = data[0]
    is_encrypted = bool(devinfo & 0x01)
    if is_encrypted:
        return None

    t: float | None = None
    h: float | None = None
    b: int | None = None

    i = 1
    while i < len(data):
        oid = data[i]
        i += 1
        if oid == 0x00:
            if i + 1 > len(data):
                break
            i += 1
        elif oid == 0x01:
            if i + 1 > len(data):
                break
            b = int(data[i])
            i += 1
        elif oid == 0x02:
            if i + 2 > len(data):
                break
            t = int.from_bytes(data[i : i + 2], "little", signed=True) * 0.01
            i += 2
        elif oid == 0x03:
            if i + 2 > len(data):
                break
            h = int.from_bytes(data[i : i + 2], "little") * 0.01
            i += 2
        else:
            # Unknown object id; stop to avoid desync on variable-size types.
            break

    if t is None and h is None and b is None:
        return None
    return t, h, b


def try_parse_atc_181a(service_data: dict[str, bytes]) -> tuple[float | None, float | None, int | None] | None:
    """
    pvvx / atc1441 custom firmware: Service Data 0x181A, cleartext temp/hum/battery.
    Tries a compact format first (0.1 °C, %RH, %bat), then an extended 19-byte layout.
    """
    data: bytes | None = None
    for u, blob in service_data.items():
        if _uuid_has_181a(u) and len(blob) >= 6:
            data = blob
            break
    if data is None:
        return None
    t: float | None = None
    h: float | None = None
    b: int | None = None
    if len(data) >= 7:
        t = int.from_bytes(data[0:2], "little", signed=True) * 0.1
        h = float(data[2])
        b = int(data[3])
    if t is not None and (-40.0 <= t <= 85.0) and (0.0 <= h <= 100.0) and (0 <= b <= 100):
        return t, h, b
    if len(data) >= 15:
        t2 = int.from_bytes(data[10:12], "little", signed=True) * 0.01
        h2 = int.from_bytes(data[12:14], "little") * 0.01
        b2 = int(data[16]) if len(data) > 16 else None
        if t2 is not None and (-40.0 <= t2 <= 85.0) and h2 and (0.0 < h2 <= 100.0) and b2 is not None and (0 <= b2 <= 100):
            return t2, h2, b2
    return None
