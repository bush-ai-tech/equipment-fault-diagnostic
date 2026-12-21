import pytest

from faultdiag.service import DiagnosticService
from faultdiag.simulator import generate, random_scenario


def open_incident(svc, kind="pump", fault="pump_cavitation", seed=4):
    sc = random_scenario("P-101", kind, seed, fault)
    sc.severity = 1.0
    for r in generate(sc):
        iid = svc.ingest(r)
        if iid:
            return iid
    raise AssertionError("no incident")


@pytest.fixture
def svc(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    return DiagnosticService(":memory:")


def test_no_ticket_until_technician_approves(svc):
    iid = open_incident(svc)
    inc = svc.store.get_incident(iid)
    assert inc["status"] == "awaiting_technician"
    assert inc["top_fault"] == "pump_cavitation"
    assert "Check first" in inc["message"]
    assert svc.pending_review(iid) is not None
    assert svc.store.list_tickets() == []

    out = svc.review(iid, technician="J. Mwangi", approved=True, notes="strainer blocked")
    assert out["status"] == "ticket_created"
    t = svc.store.list_tickets()
    assert len(t) == 1 and t[0]["fault_code"] == "pump_cavitation" and t[0]["technician"] == "J. Mwangi"
    assert t[0]["priority"] == "P2"


def test_rejected_alert_creates_no_ticket(svc):
    iid = open_incident(svc)
    out = svc.review(iid, technician="A", approved=False, notes="valve test, expected")
    assert out["status"] == "dismissed"
    assert svc.store.list_tickets() == []
    assert svc.store.get_incident(iid)["status"] == "dismissed"


def test_technician_can_correct_fault(svc):
    iid = open_incident(svc)
    svc.review(iid, technician="A", approved=True, fault_code="pump_seal_leak")
    assert svc.store.list_tickets()[0]["fault_code"] == "pump_seal_leak"


def test_cannot_review_twice(svc):
    iid = open_incident(svc)
    svc.review(iid, technician="A", approved=True)
    with pytest.raises(ValueError):
        svc.review(iid, technician="A", approved=True)
    assert len(svc.store.list_tickets()) == 1
