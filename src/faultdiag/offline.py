"""Run a scenario through detection + ranking without MQTT (used by eval and tests)."""

from __future__ import annotations

from dataclasses import dataclass

from .detector import Incident, MachineDetector
from .diagnosis import Candidate, rank_faults
from .simulator import Scenario, generate


@dataclass
class ScenarioResult:
    scenario: Scenario
    incident: Incident | None
    candidates: list[Candidate]

    @property
    def detected(self) -> bool:
        return self.incident is not None

    @property
    def top(self) -> str | None:
        return self.candidates[0].code if self.candidates else None

    @property
    def delay(self) -> int | None:
        """Steps from fault onset to incident opening (negative = before onset)."""
        if not self.incident or self.scenario.onset is None:
            return None
        return self.incident.opened_seq - self.scenario.onset


def run_scenario(sc: Scenario) -> ScenarioResult:
    det = MachineDetector(sc.machine_id, sc.kind)
    for r in generate(sc):
        inc = det.update(r.seq, r.ts, r.values)
        if inc:
            return ScenarioResult(sc, inc, rank_faults(inc))
    return ScenarioResult(sc, None, [])
