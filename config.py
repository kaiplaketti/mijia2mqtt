from __future__ import annotations

import argparse
import os
from dataclasses import dataclass

from dotenv import load_dotenv


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(slots=True)
class MqttConfig:
    host: str
    port: int = 1883
    username: str | None = None
    password: str | None = None
    client_id: str = "mijia-bridge"
    keepalive: int = 60
    qos: int = 1
    topic_prefix: str = "home/mijia"
    discovery_prefix: str = "homeassistant"
    node_id: str = "mijia_ble_bridge"
    enable_discovery: bool = True


@dataclass(slots=True)
class AppConfig:
    verbose: bool
    debug_ble: bool
    scan_interval_seconds: float
    mqtt: MqttConfig | None
    bind_keys: dict[bytes, bytes]
    # If set, only accept advertisements where local_name (Complete Local Name) starts with this
    ble_name_prefix: str | None

    @property
    def logging_only(self) -> bool:
        return self.mqtt is None


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Mijia BLE to MQTT bridge")
    parser.add_argument("-v", "--verbose", action="store_true", help="Verbose logs")
    parser.add_argument(
        "--debug-ble",
        action="store_true",
        help="Log why Xiaomi 0xFE95 advertisements are not accepted (or set MIJIA_DEBUG_BLE=1)",
    )
    parser.add_argument(
        "--scan-interval",
        type=float,
        default=None,
        help="How often to log heartbeat in seconds (default: 2.0)",
    )
    parser.add_argument("--mqtt-host", default=None, help="MQTT broker host")
    parser.add_argument("--mqtt-port", type=int, default=None, help="MQTT broker port")
    parser.add_argument("--mqtt-username", default=None, help="MQTT username")
    parser.add_argument("--mqtt-password", default=None, help="MQTT password")
    parser.add_argument("--mqtt-client-id", default=None, help="MQTT client id")
    parser.add_argument("--mqtt-keepalive", type=int, default=None, help="MQTT keepalive")
    parser.add_argument("--mqtt-qos", type=int, default=None, choices=[0, 1, 2], help="MQTT QoS")
    parser.add_argument("--topic-prefix", default=None, help="MQTT state topic prefix")
    parser.add_argument(
        "--discovery-prefix",
        default=None,
        help="Home Assistant MQTT discovery topic prefix (state topics are unchanged; Domoticz etc. use .../state JSON)",
    )
    parser.add_argument("--node-id", default=None, help="Node id in Home Assistant discovery topics")
    parser.add_argument(
        "--disable-discovery",
        action="store_true",
        help="Disable Home Assistant–style discovery topics (state/availability MQTT still published)",
    )
    parser.add_argument(
        "--ble-name-prefix",
        default=None,
        metavar="PREFIX",
        help="Only process devices whose BLE local name starts with this (or MIJIA_BLE_NAME_PREFIX in .env)",
    )
    return parser


def _parse_bind_keys() -> dict[bytes, bytes]:
    """MIJIA_BIND_KEYS=machex32:keyhex32;...  MAC 12 hex chars, key 32 hex = 16 bytes (Mi Home)."""
    raw = (os.getenv("MIJIA_BIND_KEYS") or "").strip()
    if not raw:
        return {}
    out: dict[bytes, bytes] = {}
    for part in raw.split(";"):
        part = part.strip()
        if not part or ":" not in part:
            continue
        mac_s, khex = part.split(":", 1)
        mac_s = mac_s.replace(":", "").lower()
        khex = khex.strip().lower().replace(" ", "")
        if len(mac_s) != 12 or len(khex) != 32:
            continue
        try:
            out[bytes.fromhex(mac_s)] = bytes.fromhex(khex)
        except ValueError:
            continue
    return out


def _ble_name_prefix_from_env_and_args(
    args: argparse.Namespace,
) -> str | None:
    if args.ble_name_prefix is not None and str(args.ble_name_prefix).strip() != "":
        return str(args.ble_name_prefix).strip()
    p = (os.getenv("MIJIA_BLE_NAME_PREFIX") or "").strip()
    return p or None


def load_config(argv: list[str] | None = None) -> AppConfig:
    load_dotenv()
    args = _parser().parse_args(argv)

    scan_interval = (
        args.scan_interval
        if args.scan_interval is not None
        else float(os.getenv("MIJIA_SCAN_INTERVAL_SECONDS", "2.0"))
    )
    verbose = args.verbose or _env_bool("MIJIA_VERBOSE", False)
    debug_ble = bool(args.debug_ble) or _env_bool("MIJIA_DEBUG_BLE", False)
    bind_keys = _parse_bind_keys()
    ble_name_prefix = _ble_name_prefix_from_env_and_args(args)

    host = args.mqtt_host or os.getenv("MQTT_HOST")
    if not host:
        return AppConfig(
            verbose=verbose,
            debug_ble=debug_ble,
            scan_interval_seconds=scan_interval,
            mqtt=None,
            bind_keys=bind_keys,
            ble_name_prefix=ble_name_prefix,
        )

    mqtt = MqttConfig(
        host=host,
        port=args.mqtt_port or int(os.getenv("MQTT_PORT", "1883")),
        username=args.mqtt_username or os.getenv("MQTT_USERNAME"),
        password=args.mqtt_password or os.getenv("MQTT_PASSWORD"),
        client_id=args.mqtt_client_id or os.getenv("MQTT_CLIENT_ID", "mijia-bridge"),
        keepalive=args.mqtt_keepalive or int(os.getenv("MQTT_KEEPALIVE", "60")),
        qos=args.mqtt_qos if args.mqtt_qos is not None else int(os.getenv("MQTT_QOS", "1")),
        topic_prefix=args.topic_prefix or os.getenv("MQTT_TOPIC_PREFIX", "home/mijia"),
        discovery_prefix=args.discovery_prefix or os.getenv("MQTT_DISCOVERY_PREFIX", "homeassistant"),
        node_id=args.node_id or os.getenv("MQTT_NODE_ID", "mijia_ble_bridge"),
        enable_discovery=not args.disable_discovery and _env_bool("MQTT_ENABLE_DISCOVERY", True),
    )

    return AppConfig(
        verbose=verbose,
        debug_ble=debug_ble,
        scan_interval_seconds=scan_interval,
        mqtt=mqtt,
        bind_keys=bind_keys,
        ble_name_prefix=ble_name_prefix,
    )
