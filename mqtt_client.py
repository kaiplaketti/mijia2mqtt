from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass

import paho.mqtt.client as mqtt

from config import MqttConfig
from models import SensorReading

LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class PublishMessage:
    topic: str
    payload: str
    retain: bool = False


class MqttPublisher:
    def __init__(self, config: MqttConfig) -> None:
        self._config = config
        self._client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=config.client_id)
        if config.username:
            self._client.username_pw_set(config.username, config.password)
        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._connected = False

    @property
    def is_connected(self) -> bool:
        return self._connected

    def connect(self) -> None:
        self._client.reconnect_delay_set(min_delay=1, max_delay=30)
        delay = 2.0
        while True:
            try:
                self._client.connect(
                    self._config.host, self._config.port, keepalive=self._config.keepalive
                )
                self._client.loop_start()
                LOGGER.info("MQTT connected to %s:%s", self._config.host, self._config.port)
                return
            except OSError as e:
                LOGGER.warning(
                    "MQTT connect to %s:%s failed (%s); retrying in %.0fs",
                    self._config.host,
                    self._config.port,
                    e,
                    delay,
                )
                time.sleep(delay)
                delay = min(delay * 1.5, 60.0)

    def disconnect(self) -> None:
        self._client.loop_stop()
        self._client.disconnect()
        LOGGER.info("MQTT disconnected")

    def publish_messages(self, messages: list[PublishMessage], qos: int | None = None) -> None:
        for message in messages:
            self._client.publish(
                message.topic,
                payload=message.payload,
                qos=self._config.qos if qos is None else qos,
                retain=message.retain,
            )

    def publish_reading(self, reading: SensorReading) -> None:
        prefix = f"{self._config.topic_prefix}/{reading.device_id}"
        payload = json.dumps(reading.to_dict(), separators=(",", ":"))
        messages = [
            PublishMessage(topic=f"{prefix}/state", payload=payload, retain=True),
            PublishMessage(topic=f"{prefix}/availability", payload="online", retain=True),
        ]
        self.publish_messages(messages)

    def publish_availability(self, device_id: str, status: str) -> None:
        self.publish_messages(
            [
                PublishMessage(
                    topic=f"{self._config.topic_prefix}/{device_id}/availability",
                    payload=status,
                    retain=True,
                )
            ]
        )

    def _on_connect(self, client, userdata, flags, reason_code, properties) -> None:  # noqa: ANN001
        self._connected = True
        LOGGER.info("MQTT connected (%s)", reason_code)

    def _on_disconnect(self, client, userdata, flags, reason_code, properties) -> None:  # noqa: ANN001
        self._connected = False
        LOGGER.warning("MQTT disconnected (%s)", reason_code)
