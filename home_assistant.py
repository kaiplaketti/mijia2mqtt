"""Home Assistant–compatible MQTT discovery payloads.

Sensor state and availability are published from ``mqtt_client``; those topics work
with Domoticz and other subscribers. Discovery topics under ``config.discovery_prefix``
follow Home Assistant’s convention; Domoticz normally uses the JSON state topics instead.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from config import MqttConfig
from ha_common import build_availability_fields, build_device_info
from models import SensorReading
from mqtt_client import PublishMessage


@dataclass(slots=True)
class DiscoveryPayload:
    topic: str
    payload: str


def _device_descriptor(device_id: str) -> dict[str, object]:
    return build_device_info(
        identifiers=[f"mijia_{device_id}"],
        name=f"Mijia {device_id}",
        manufacturer="Xiaomi",
        model="Mijia LCD Thermometer Hygrometer",
    )


def _sensor_topic(config: MqttConfig, device_id: str, measurement: str) -> str:
    return f"{config.discovery_prefix}/sensor/{config.node_id}/{device_id}_{measurement}/config"


def _sensor_config(
    *,
    config: MqttConfig,
    device_id: str,
    object_id: str,
    name: str,
    unit: str,
    device_class: str | None,
    state_class: str | None = "measurement",
    value_template: str,
) -> PublishMessage:
    state_topic = f"{config.topic_prefix}/{device_id}/state"
    availability_topic = f"{config.topic_prefix}/{device_id}/availability"
    payload = {
        "name": name,
        "unique_id": f"{config.node_id}_{device_id}_{object_id}",
        "state_topic": state_topic,
        "value_template": value_template,
        "unit_of_measurement": unit,
        "device": _device_descriptor(device_id),
    }
    payload.update(
        build_availability_fields(
            availability_topic=availability_topic,
            payload_available="online",
            payload_not_available="offline",
        )
    )
    if device_class:
        payload["device_class"] = device_class
    if state_class:
        payload["state_class"] = state_class

    return PublishMessage(
        topic=_sensor_topic(config, device_id, object_id),
        payload=json.dumps(payload, separators=(",", ":")),
        retain=True,
    )


def build_discovery_messages(config: MqttConfig, reading: SensorReading) -> list[PublishMessage]:
    messages = [
        _sensor_config(
            config=config,
            device_id=reading.device_id,
            object_id="temperature",
            name=f"Mijia {reading.device_id} Temperature",
            unit="°C",
            device_class="temperature",
            value_template="{{ value_json.temperature_c }}",
        ),
        _sensor_config(
            config=config,
            device_id=reading.device_id,
            object_id="humidity",
            name=f"Mijia {reading.device_id} Humidity",
            unit="%",
            device_class="humidity",
            value_template="{{ value_json.humidity_pct }}",
        ),
    ]

    if reading.battery_pct is not None:
        messages.append(
            _sensor_config(
                config=config,
                device_id=reading.device_id,
                object_id="battery",
                name=f"Mijia {reading.device_id} Battery",
                unit="%",
                device_class="battery",
                state_class=None,
                value_template="{{ value_json.battery_pct }}",
            )
        )

    return messages
