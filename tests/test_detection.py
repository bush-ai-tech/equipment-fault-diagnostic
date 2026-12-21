import pytest

from faultdiag.machines import MACHINE_TYPES, all_fault_codes
from faultdiag.offline import run_scenario
from faultdiag.simulator import Scenario, random_scenario


@pytest.mark.parametrize("kind", list(MACHINE_TYPES))
def test_normal_runs_raise_no_incident(kind):
    for seed in range(5):
        assert not run_scenario(random_scenario("M-1", kind, seed, None)).detected


@pytest.mark.parametrize("kind,fault", [(k, f) for k in MACHINE_TYPES for f in all_fault_codes(k)])
def test_clear_fault_detected_after_onset_and_ranked_first(kind, fault):
    sc = random_scenario("M-1", kind, 3, fault)
    sc.severity = 1.0
    res = run_scenario(sc)
    assert res.detected
    assert res.delay >= 0
    assert res.top == fault


def test_hard_limit_breach_is_flagged():
    sc = Scenario("P-1", "pump", seed=1, fault="pump_bearing_wear", onset=150, ramp=20, severity=2.0)
    res = run_scenario(sc)
    vib = next(e for e in res.incident.evidence if e.sensor == "vibration_mm_s")
    assert vib.limit_breach == "high"
