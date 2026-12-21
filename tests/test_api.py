import importlib

from fastapi.testclient import TestClient

from faultdiag.simulator import generate, random_scenario


def make_client(monkeypatch, tmp_path):
    monkeypatch.setenv("MQTT_ENABLED", "0")
    monkeypatch.setenv("FAULTDIAG_DB", str(tmp_path / "t.db"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    import faultdiag.config, faultdiag.api
    importlib.reload(faultdiag.config)
    api = importlib.reload(faultdiag.api)
    return TestClient(api.app)


def test_http_ingest_review_and_ticket(monkeypatch, tmp_path):
    with make_client(monkeypatch, tmp_path) as c:
        sc = random_scenario("G-201", "generator", 7, "gen_low_oil_pressure")
        sc.severity = 1.0
        iid = None
        for r in generate(sc):
            iid = c.post("/readings", json=r.__dict__).json()["incident_id"] or iid
            if iid:
                break
        assert iid
        inc = c.get(f"/incidents/{iid}").json()
        assert inc["status"] == "awaiting_technician"
        assert inc["pending_review"]["candidates"][0]["code"] == "gen_low_oil_pressure"
        assert c.get("/tickets").json() == []

        assert c.post(f"/incidents/{iid}/review", json={"technician": "T1", "approved": True,
                                                        "fault_code": "nope"}).status_code == 422
        r = c.post(f"/incidents/{iid}/review", json={"technician": "T1", "approved": True})
        assert r.status_code == 200 and r.json()["ticket"]["priority"] == "P1"
        assert c.post(f"/incidents/{iid}/review", json={"technician": "T1", "approved": True}).status_code == 409
        assert len(c.get("/tickets").json()) == 1
