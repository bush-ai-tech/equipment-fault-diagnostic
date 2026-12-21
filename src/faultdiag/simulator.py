"""Sensor simulator with fault injection.

Generates realistic-looking telemetry for pumps, generators and asphalt drum dryers,
optionally with a fault injected at a known time. Readings can be published to an
MQTT broker (``python -m faultdiag.simulator``) or consumed directly (evaluation).

Normal operation is not perfectly flat on purpose: there is measurement noise,
a slow ambient drift and occasional legitimate load changes, so the detector has
to avoid false alarms as well as catch faults.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import time
from dataclasses import asdict, dataclass
from typing import Iterator

from .machines import MACHINE_TYPES

# Fault effect profiles at severity 1.0: sensor -> (effect, magnitude).
#   ramp:  value drifts linearly by `magnitude` over the ramp period
#   noise: extra random noise with std `magnitude` (fades in over the ramp)
FAULT_EFFECTS: dict[str, dict[str, tuple[str, float]]] = {
    # pump
    "pump_bearing_wear": {"vibration_mm_s": ("ramp", 3.5), "bearing_temp_c": ("ramp", 9.0)},
    "pump_cavitation": {
        "suction_pressure_bar": ("ramp", -0.55),
        "vibration_mm_s": ("noise", 0.9),
        "discharge_pressure_bar": ("noise", 0.35),
    },
    "pump_seal_leak": {"discharge_pressure_bar": ("ramp", -1.1), "motor_current_a": ("ramp", -2.0)},
    "pump_discharge_blockage": {"discharge_pressure_bar": ("ramp", 1.6), "motor_current_a": ("ramp", -3.5)},
    # generator
    "gen_cooling_failure": {"coolant_temp_c": ("ramp", 14.0), "exhaust_temp_c": ("ramp", 25.0)},
    "gen_low_oil_pressure": {"oil_pressure_bar": ("ramp", -1.4)},
    "gen_injector_fault": {"exhaust_temp_c": ("noise", 22.0), "vibration_mm_s": ("ramp", 1.6)},
    # asphalt drum
    "drum_trunnion_wear": {"vibration_mm_s": ("ramp", 3.0), "trunnion_temp_c": ("ramp", 10.0)},
    "drum_baghouse_clog": {"baghouse_dp_mbar": ("ramp", 7.0)},
    "drum_burner_fault": {"exhaust_temp_c": ("ramp", -30.0), "burner_fuel_lph": ("noise", 35.0)},
}


@dataclass
class Scenario:
    machine_id: str
    kind: str
    seed: int
    steps: int = 600
    fault: str | None = None  # fault code, "sensor_stuck", or None for a normal run
    onset: int | None = None  # step at which the fault starts
    ramp: int = 120  # steps for the fault to reach full effect
    severity: float = 1.0  # 0.4 = mild, 1.0 = clear
    stuck_sensor: str | None = None


@dataclass
class Reading:
    machine_id: str
    kind: str
    seq: int
    ts: float
    values: dict[str, float]

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, raw: str | bytes) -> "Reading":
        return cls(**json.loads(raw))


def generate(sc: Scenario, start_ts: float = 0.0, period_s: float = 1.0) -> Iterator[Reading]:
    """Yield one reading per step for the scenario (deterministic per seed)."""
    mt = MACHINE_TYPES[sc.kind]
    rng = random.Random(sc.seed)
    drift_phase = rng.uniform(0, 2 * math.pi)
    effects = FAULT_EFFECTS.get(sc.fault or "", {})
    stuck_value: float | None = None

    # Legitimate operating changes: one or two load steps per run on generators and
    # drums (more load -> slightly higher temperatures and fuel). Not faults.
    load_steps: list[tuple[int, float]] = []
    if sc.kind in ("generator", "asphalt_drum"):
        for _ in range(rng.randint(0, 2)):
            load_steps.append((rng.randint(80, sc.steps - 50), rng.uniform(-0.12, 0.12)))

    for step in range(sc.steps):
        load = 1.0 + sum(d for s, d in load_steps if step >= s)
        values: dict[str, float] = {}
        for s in mt.sensors:
            drift = 0.6 * s.noise * math.sin(drift_phase + step / 150.0)
            base = s.nominal
            if s.name in ("load_kw", "burner_fuel_lph"):
                base = s.nominal * load
            elif s.name in ("exhaust_temp_c", "coolant_temp_c"):
                base = s.nominal + (load - 1.0) * (0.25 * s.nominal if s.name == "exhaust_temp_c" else 20.0)
            v = base + drift + rng.gauss(0, s.noise)

            if sc.fault and sc.onset is not None and step >= sc.onset and s.name in effects:
                frac = min(1.0, (step - sc.onset) / max(1, sc.ramp))
                effect, mag = effects[s.name]
                if effect == "ramp":
                    v += frac * mag * sc.severity
                elif effect == "noise":
                    v += rng.gauss(0, frac * mag * sc.severity)
            values[s.name] = round(v, 3)

        if sc.fault == "sensor_stuck" and sc.onset is not None and step >= sc.onset and sc.stuck_sensor:
            if stuck_value is None:
                stuck_value = values[sc.stuck_sensor]
            values[sc.stuck_sensor] = stuck_value

        yield Reading(sc.machine_id, sc.kind, step, start_ts + step * period_s, values)


def random_scenario(machine_id: str, kind: str, seed: int, fault: str | None) -> Scenario:
    """Build a scenario with randomised onset, ramp length and severity."""
    rng = random.Random(seed * 7919 + 17)
    sc = Scenario(machine_id=machine_id, kind=kind, seed=seed, fault=fault)
    if fault:
        sc.onset = rng.randint(200, 330)
        sc.ramp = rng.randint(60, 200)
        sc.severity = round(rng.uniform(0.4, 1.0), 2)
        if fault == "sensor_stuck":
            sc.stuck_sensor = rng.choice([s.name for s in MACHINE_TYPES[kind].sensors])
    return sc


def topic_for(site: str, machine_id: str) -> str:
    return f"plant/{site}/{machine_id}/telemetry"


def main() -> None:  # pragma: no cover - CLI
    import paho.mqtt.client as mqtt

    p = argparse.ArgumentParser(description="Publish simulated sensor telemetry over MQTT")
    p.add_argument("--host", default="localhost")
    p.add_argument("--port", type=int, default=1883)
    p.add_argument("--site", default="site1")
    p.add_argument("--machine", action="append", default=None,
                   help="machine_id:kind[:fault[:onset]] e.g. P-101:pump:pump_cavitation:120 (repeatable)")
    p.add_argument("--steps", type=int, default=600)
    p.add_argument("--rate", type=float, default=10.0, help="readings per second per machine (0 = as fast as possible)")
    p.add_argument("--seed", type=int, default=1)
    args = p.parse_args()

    specs = args.machine or ["P-101:pump", "G-201:generator:gen_cooling_failure:200", "D-301:asphalt_drum"]
    scenarios = []
    for i, spec in enumerate(specs):
        parts = spec.split(":")
        mid, kind = parts[0], parts[1]
        fault = parts[2] if len(parts) > 2 else None
        sc = random_scenario(mid, kind, args.seed + i, fault)
        sc.steps = args.steps
        if len(parts) > 3:
            sc.onset = int(parts[3])
        scenarios.append(sc)

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"simulator-{args.seed}")
    client.connect(args.host, args.port)
    client.loop_start()
    gens = [generate(sc, start_ts=time.time()) for sc in scenarios]
    for sc in scenarios:
        print(f"publishing {sc.machine_id} ({sc.kind}) fault={sc.fault} onset={sc.onset}")
    for batch in zip(*gens):
        for r in batch:
            client.publish(topic_for(args.site, r.machine_id), r.to_json(), qos=1).wait_for_publish()
        if args.rate > 0:
            time.sleep(1.0 / args.rate)
    client.loop_stop()
    client.disconnect()


if __name__ == "__main__":  # pragma: no cover
    main()
