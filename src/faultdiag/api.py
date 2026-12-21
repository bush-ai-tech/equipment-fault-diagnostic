"""FastAPI service: incidents, technician review and maintenance tickets."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .config import settings
from .machines import MACHINE_TYPES, all_fault_codes
from .service import DiagnosticService
from .simulator import Reading

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

service = DiagnosticService(settings.db_path)
ingest = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global ingest
    if settings.mqtt_enabled:
        from .mqtt_ingest import MqttIngest

        ingest = MqttIngest(service, settings.mqtt_host, settings.mqtt_port, settings.mqtt_topic)
        ingest.start()
    yield
    if ingest:
        ingest.stop()


app = FastAPI(title="Equipment fault diagnostic assistant", version="0.1.0", lifespan=lifespan)


class ReviewIn(BaseModel):
    technician: str = Field(min_length=1, description="Name or ID of the technician confirming")
    approved: bool = Field(description="true creates a maintenance ticket, false dismisses the alert")
    fault_code: str | None = Field(None, description="Correct the diagnosed fault, if needed")
    notes: str | None = None


class ReadingIn(BaseModel):
    machine_id: str
    kind: str
    seq: int
    ts: float
    values: dict[str, float]


@app.get("/health")
def health():
    return {"status": "ok", "mqtt_messages": ingest.messages if ingest else 0}


@app.get("/machines")
def machines():
    return [{"machine_id": mid, **info, "open_incident": service.open_incident.get(mid)}
            for mid, info in service.last_seen.items()]


@app.get("/incidents")
def incidents(status: str | None = None):
    return service.store.list_incidents(status)


@app.get("/incidents/{incident_id}")
def incident(incident_id: str):
    inc = service.store.get_incident(incident_id)
    if not inc:
        raise HTTPException(404, "incident not found")
    inc["pending_review"] = service.pending_review(incident_id)
    return inc


@app.post("/incidents/{incident_id}/review")
def review(incident_id: str, body: ReviewIn):
    inc = service.store.get_incident(incident_id)
    if not inc:
        raise HTTPException(404, "incident not found")
    if body.fault_code and body.fault_code not in all_fault_codes(inc["kind"]):
        raise HTTPException(422, f"unknown fault code for {inc['kind']}: {body.fault_code}")
    try:
        return service.review(incident_id, body.technician, body.approved, body.fault_code, body.notes)
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@app.get("/tickets")
def tickets():
    return service.store.list_tickets()


@app.post("/readings", status_code=202)
def post_reading(r: ReadingIn):
    """HTTP ingest for gateways that cannot speak MQTT."""
    if r.kind not in MACHINE_TYPES:
        raise HTTPException(422, f"unknown machine kind {r.kind}")
    iid = service.ingest(Reading(**r.model_dump()))
    return {"incident_id": iid}
