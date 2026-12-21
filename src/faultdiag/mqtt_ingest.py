"""MQTT subscriber: feeds telemetry messages into the diagnostic service."""

from __future__ import annotations

import logging

import paho.mqtt.client as mqtt

from .service import DiagnosticService
from .simulator import Reading

log = logging.getLogger(__name__)


class MqttIngest:
    def __init__(self, service: DiagnosticService, host: str, port: int, topic: str):
        self.service, self.topic = service, topic
        self.messages = 0
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="faultdiag-ingest")
        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message
        self.host, self.port = host, port

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        log.info("MQTT connected (%s), subscribing %s", reason_code, self.topic)
        client.subscribe(self.topic, qos=1)

    def _on_message(self, client, userdata, msg):
        try:
            self.service.ingest(Reading.from_json(msg.payload))
            self.messages += 1
        except Exception:
            log.exception("bad message on %s", msg.topic)

    def start(self) -> None:
        self.client.connect_async(self.host, self.port)
        self.client.loop_start()

    def stop(self) -> None:
        self.client.loop_stop()
        self.client.disconnect()
