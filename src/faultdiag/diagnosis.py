"""Rule-based fault ranking from sensor evidence.

Each known fault has a signature (which sensors move, and how). Candidates are
scored by how well the observed evidence matches; the top candidates and their
check-lists go to the operator. This part is deterministic and explainable, so it
can be tested and evaluated without an LLM.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .detector import Incident
from .machines import MACHINE_TYPES, SENSOR_STUCK, FaultSignature


@dataclass
class Candidate:
    code: str
    title: str
    score: float
    confidence: float
    severity: str
    matched: list[str]
    contradicted: list[str]
    checks: list[str]


def rank_faults(incident: Incident) -> list[Candidate]:
    mt = MACHINE_TYPES[incident.kind]
    ev = {e.sensor: e for e in incident.evidence}
    lead = min((e for e in incident.evidence if e.first_flag_seq is not None),
               key=lambda e: e.first_flag_seq, default=None)

    scored: list[tuple[float, FaultSignature, list[str], list[str]]] = []

    flat = [e for e in incident.evidence if e.flat]
    if flat:
        names = [e.sensor for e in flat]
        scored.append((4.0, SENSOR_STUCK, [f"{n} flat-lined" for n in names], []))

    for sig in mt.faults:
        score, matched, contradicted = 0.0, [], []
        for sensor, effect in sig.effects.items():
            e = ev.get(sensor)
            if not e:
                continue
            if effect in e.effects:
                score += 1.5 if sensor in sig.required else 1.0
                matched.append(f"{sensor} {effect}")
                if lead and lead.sensor == sensor:
                    score += 0.5
            elif e.effects:
                score -= 1.0
                contradicted.append(f"{sensor} is {'/'.join(sorted(e.effects))}, expected {effect}")
            elif sensor in sig.required:
                score -= 0.5
                contradicted.append(f"{sensor} not yet {effect}")
        if not matched:
            continue
        # abnormal sensors the fault does not explain count against it
        for e in incident.abnormal:
            if e.sensor not in sig.effects and not e.flat:
                score -= 0.5
                contradicted.append(f"{e.sensor} {'/'.join(sorted(e.effects)) or 'limit'} not explained")
        scored.append((score, sig, matched, contradicted))

    scored.sort(key=lambda t: t[0], reverse=True)
    if not scored:
        return []
    z = sum(math.exp(s) for s, *_ in scored)
    return [
        Candidate(sig.code, sig.title, round(s, 2), round(math.exp(s) / z, 2), sig.severity,
                  m, c, list(sig.checks))
        for s, sig, m, c in scored
    ]
