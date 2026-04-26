from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass, field

from ble_scanner import MijiaBleScanner
from config import AppConfig, MqttConfig
from home_assistant import build_discovery_messages
from models import SensorReading
from mqtt_client import MqttPublisher

LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class BridgeRuntime:
    config: AppConfig
    mqtt: MqttPublisher | None = None
    seen_discovery: set[str] = field(default_factory=set)

    def handle_reading(self, reading: SensorReading) -> None:
        if self.config.verbose:
            LOGGER.info("reading=%s", json.dumps(reading.to_dict(), separators=(",", ":")))
        else:
            LOGGER.info(
                "device=%s temp=%sC humidity=%s%% battery=%s%% rssi=%s",
                reading.device_id,
                reading.temperature_c,
                reading.humidity_pct,
                reading.battery_pct,
                reading.rssi,
            )

        if self.mqtt is None:
            return

        self.mqtt.publish_reading(reading)
        mqtt_config = self.config.mqtt
        if (
            mqtt_config is not None
            and mqtt_config.enable_discovery
            and reading.device_id not in self.seen_discovery
        ):
            discovery = build_discovery_messages(mqtt_config, reading)
            self.mqtt.publish_messages(discovery)
            self.seen_discovery.add(reading.device_id)
            LOGGER.info("published Home Assistant–compatible MQTT discovery for %s", reading.device_id)


def _connect_mqtt_async(runtime: BridgeRuntime, mqtt_config: MqttConfig) -> None:
    try:
        pub = MqttPublisher(mqtt_config)
        pub.connect()
        runtime.mqtt = pub
    except Exception:
        LOGGER.exception("MQTT connect failed after retries; continuing BLE-only with logs")


async def run_bridge(config: AppConfig) -> None:
    # Start BLE immediately; MQTT connects in a thread so a slow or missing broker
    # never blocks scanning (previously the whole process died before BLE started).
    runtime = BridgeRuntime(config=config, mqtt=None)
    if config.mqtt is not None:
        threading.Thread(
            target=_connect_mqtt_async,
            name="mijia-mqtt",
            args=(runtime, config.mqtt),
            daemon=True,
        ).start()
    else:
        LOGGER.warning("MQTT parameters are missing; running in logging-only mode")

    scanner = MijiaBleScanner(
        on_reading=runtime.handle_reading,
        debug_ble=config.debug_ble,
        bind_keys=config.bind_keys,
        ble_name_prefix=config.ble_name_prefix,
    )
    await scanner.start()

    try:
        while True:
            await scanner.wait(config.scan_interval_seconds)
    except KeyboardInterrupt:
        LOGGER.info("Shutdown requested")
    finally:
        await scanner.stop()
        if runtime.mqtt is not None:
            for device_id in runtime.seen_discovery:
                runtime.mqtt.publish_availability(device_id, "offline")
            runtime.mqtt.disconnect()
