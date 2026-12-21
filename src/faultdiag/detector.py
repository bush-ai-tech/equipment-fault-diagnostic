"""Streaming anomaly detection per machine.

For every sensor the detector learns a baseline (mean and noise level) during a
warm-up period, then watches for:

* hard limit breaches (operator alarm limits),
* sustained level shifts (two-sided CUSUM on the standardised residual),
* abnormal noise (short-term variability of first differences, so slow trends
  are not mistaken for noise),
* a flat-lined signal (sensor stuck or signal lost).

When the first flag is raised the machine enters an evidence window. At the end
of the window every sensor is summarised (direction of shift, noise ratio,
flat-line) and an ``Incident`` is emitted for diagnosis.

Changes of operating point (a step in the load channel without extra noise) are
treated as normal: baselines are re-learned instead of raising an incident.
"""

from __future__ import annotations

import math
import statistics
from collections import deque
from dataclasses import dataclass, field

from .machines import MACHINE_TYPES, MachineType

# Channel that represents the operating point of each machine type, if any.
LOAD_CHANNEL = {"generator": "load_kw", "asphalt_drum": "burner_fuel_lph"}
# Sensors whose normal value follows the operating point (re-learned after a load change).
LOAD_SENSITIVE = {
    "generator": ("load_kw", "exhaust_temp_c", "coolant_temp_c"),
    "asphalt_drum": ("burner_fuel_lph", "exhaust_temp_c"),
}


@dataclass
class SensorEvidence:
    sensor: str
    unit: str
    baseline: float
    current: float
    shift_sd: float  # (window mean - baseline) / baseline noise
    direction: str | None  # "up" | "down" | None
    noise_ratio: float  # short-term noise / baseline noise
    noisy: bool
    flat: bool
    limit_breach: str | None  # "high" | "low" | None
    first_flag_seq: int | None

    @property
    def effects(self) -> set[str]:
        out: set[str] = set()
        if self.direction:
            out.add(self.direction)
        if self.noisy:
            out.add("noisy")
        if self.flat:
            out.add("flat")
        return out


@dataclass
class Incident:
    machine_id: str
    kind: str
    opened_seq: int
    opened_ts: float
    diagnosed_seq: int
    trigger: str  # human-readable first trigger
    evidence: list[SensorEvidence]

    @property
    def abnormal(self) -> list[SensorEvidence]:
        return [e for e in self.evidence if e.effects or e.limit_breach]


@dataclass
class _SensorState:
    name: str
    unit: str
    low_limit: float | None
    high_limit: float | None
    warm: list[float] = field(default_factory=list)
    mu: float = 0.0
    sd: float = 1.0
    diff_sd: float = 1.0
    ready: bool = False
    cusum_pos: float = 0.0
    cusum_neg: float = 0.0
    recent: deque = field(default_factory=lambda: deque(maxlen=40))
    first_flag_seq: int | None = None
    limit_breach: str | None = None
    warmup: int = 100

    def reset(self, warmup: int = 100) -> None:
        self.warmup = warmup
        self.warm.clear()
        self.ready = False
        self.cusum_pos = self.cusum_neg = 0.0
        self.first_flag_seq = None
        self.limit_breach = None


class MachineDetector:
    WARMUP = 100
    RELEARN = 30  # samples to re-learn a baseline after an operating point change
    CUSUM_K = 1.0  # slack, in baseline standard deviations
    CUSUM_H = 12.0  # decision threshold
    NOISE_RATIO = 2.2  # short-term noise vs baseline noise
    NOISE_WINDOW = 30
    FLAT_WINDOW = 15
    EVIDENCE_WINDOW = 40
    BASELINE_ALPHA = 0.01  # slow baseline tracking (ambient drift); faults still show as residual

    def __init__(self, machine_id: str, kind: str):
        self.machine_id = machine_id
        self.kind = kind
        self.mt: MachineType = MACHINE_TYPES[kind]
        self.sensors = {
            s.name: _SensorState(s.name, s.unit, s.low_limit, s.high_limit) for s in self.mt.sensors
        }
        self.pending_since: int | None = None
        self.pending_ts: float = 0.0
        self.trigger: str = ""
        self.incident_open = False  # suppress new incidents until resolved
        self.events: list[str] = []

    # -- public -----------------------------------------------------------------
    def update(self, seq: int, ts: float, values: dict[str, float]) -> Incident | None:
        flagged: list[str] = []
        for name, st in self.sensors.items():
            if name not in values:
                continue
            x = float(values[name])
            st.recent.append(x)
            if not st.ready:
                self._warm(st, x)
                why = self._check_limits(st, x, seq)
                if why:
                    flagged.append(why)
                continue
            why = self._check(st, x, seq)
            if why:
                flagged.append(why)

        if self.incident_open:
            return None

        if flagged and self._is_operating_point_change():
            self.events.append(f"seq {seq}: operating point change, re-learning load-dependent baselines")
            for name in LOAD_SENSITIVE[self.kind]:
                self.sensors[name].reset(self.RELEARN)
            # keep a pending incident only if a sensor that does not follow load is abnormal
            if not any(st.first_flag_seq is not None for st in self.sensors.values()):
                self.pending_since = None
            return None

        if self.pending_since is None and flagged:
            self.pending_since = seq
            self.pending_ts = ts
            self.trigger = flagged[0]

        if self.pending_since is not None and seq - self.pending_since >= self.EVIDENCE_WINDOW:
            incident = self._build_incident(seq)
            self.incident_open = True
            self.pending_since = None
            return incident
        return None

    def resolve(self) -> None:
        """Close the open incident and re-learn baselines (e.g. after repair)."""
        self.incident_open = False
        self.pending_since = None
        for st in self.sensors.values():
            st.reset()

    # -- internals --------------------------------------------------------------
    def _warm(self, st: _SensorState, x: float) -> None:
        st.warm.append(x)
        if len(st.warm) >= st.warmup:
            st.mu = statistics.fmean(st.warm)
            diffs = [b - a for a, b in zip(st.warm, st.warm[1:])]
            # noise level from first differences: robust to slow drift
            st.diff_sd = max(statistics.pstdev(diffs), 1e-6)
            st.sd = max(st.diff_sd / math.sqrt(2), 1e-6)
            st.ready = True
            st.warm.clear()

    def _noise_ratio(self, st: _SensorState) -> float:
        r = list(st.recent)[-self.NOISE_WINDOW:]
        if len(r) < 10:
            return 1.0
        diffs = [b - a for a, b in zip(r, r[1:])]
        return statistics.pstdev(diffs) / st.diff_sd

    def _is_flat(self, st: _SensorState) -> bool:
        r = list(st.recent)[-self.FLAT_WINDOW:]
        return len(r) == self.FLAT_WINDOW and max(r) == min(r)

    def _check_limits(self, st: _SensorState, x: float, seq: int) -> str | None:
        why = None
        if st.high_limit is not None and x >= st.high_limit:
            st.limit_breach, why = "high", f"{st.name} above alarm limit ({x:.2f} ≥ {st.high_limit})"
        elif st.low_limit is not None and x <= st.low_limit:
            st.limit_breach, why = "low", f"{st.name} below alarm limit ({x:.2f} ≤ {st.low_limit})"
        if why and st.first_flag_seq is None:
            st.first_flag_seq = seq
        return why

    def _check(self, st: _SensorState, x: float, seq: int) -> str | None:
        z = (x - st.mu) / st.sd
        if st.first_flag_seq is None:
            st.mu += self.BASELINE_ALPHA * (x - st.mu)
        st.cusum_pos = max(0.0, st.cusum_pos + z - self.CUSUM_K)
        st.cusum_neg = max(0.0, st.cusum_neg - z - self.CUSUM_K)
        why = self._check_limits(st, x, seq)
        if why:
            return why
        if st.cusum_pos > self.CUSUM_H:
            why = f"{st.name} drifting up"
        elif st.cusum_neg > self.CUSUM_H:
            why = f"{st.name} drifting down"
        elif self._is_flat(st):
            why = f"{st.name} flat-lined"
        elif self._noise_ratio(st) > self.NOISE_RATIO:
            why = f"{st.name} unstable / noisy"
        else:
            return None
        if st.first_flag_seq is None:
            st.first_flag_seq = seq
        return why

    def _is_operating_point_change(self) -> bool:
        """A clean step in the load channel (no extra noise) means the operator changed load."""
        ch = LOAD_CHANNEL.get(self.kind)
        if not ch:
            return False
        st = self.sensors[ch]
        if not st.ready or st.first_flag_seq is None or st.limit_breach:
            return False
        return self._noise_ratio(st) < self.NOISE_RATIO and not self._is_flat(st)

    def _build_incident(self, seq: int) -> Incident:
        ev: list[SensorEvidence] = []
        n = self.EVIDENCE_WINDOW
        for st in self.sensors.values():
            if not st.ready:
                continue
            r = list(st.recent)[-n:]
            mean = statistics.fmean(r)
            shift = (mean - st.mu) / st.sd
            noise_ratio = self._noise_ratio(st)
            flat = self._is_flat(st)
            noisy = noise_ratio > self.NOISE_RATIO and not flat
            # standard error of the window mean, inflated if the signal is noisy
            se = st.sd * max(1.0, noise_ratio) / math.sqrt(n)
            direction = None
            if abs(mean - st.mu) > 4 * se and abs(shift) > 2.0 and not flat:
                direction = "up" if shift > 0 else "down"
            ev.append(SensorEvidence(
                sensor=st.name, unit=st.unit, baseline=round(st.mu, 3), current=round(r[-1], 3),
                shift_sd=round(shift, 2), direction=direction, noise_ratio=round(noise_ratio, 2),
                noisy=noisy, flat=flat, limit_breach=st.limit_breach, first_flag_seq=st.first_flag_seq,
            ))
        return Incident(self.machine_id, self.kind, self.pending_since or seq, self.pending_ts, seq,
                        self.trigger, ev)
