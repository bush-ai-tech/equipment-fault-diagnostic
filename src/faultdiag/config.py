from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    mqtt_host: str = os.getenv("MQTT_HOST", "localhost")
    mqtt_port: int = int(os.getenv("MQTT_PORT", "1883"))
    mqtt_topic: str = os.getenv("MQTT_TOPIC", "plant/+/+/telemetry")
    mqtt_enabled: bool = os.getenv("MQTT_ENABLED", "1") == "1"
    db_path: str = os.getenv("FAULTDIAG_DB", "faultdiag.db")
    llm_model: str = os.getenv("FAULTDIAG_LLM_MODEL", "claude-opus-5-5")
    llm_enabled: bool = os.getenv("FAULTDIAG_LLM", "auto") != "off"


settings = Settings()
