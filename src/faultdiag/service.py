"""Ties detection, the incident graph and storage together."""

from __future__ import annotations

import logging
import sqlite3
import threading
from dataclasses import asdict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from .detector import MachineDetector
from .graph import build_graph
from .machines import MACHINE_TYPES
from .simulator import Reading
from .store import Store
from .tracing import flush, graph_callbacks

log = logging.getLogger(__name__)


class DiagnosticService:
    def __init__(self, db_path: str = ":memory:", durable_checkpoints: bool = True):
        self.store = Store(db_path)
        if durable_checkpoints and db_path != ":memory:":
            from langgraph.checkpoint.sqlite import SqliteSaver

            saver = SqliteSaver(sqlite3.connect(db_path + ".checkpoints", check_same_thread=False))
        else:
            saver = InMemorySaver()
        self.graph = build_graph(self.store, saver)
        self.detectors: dict[str, MachineDetector] = {}
        self.last_seen: dict[str, dict] = {}
        self.open_incident: dict[str, str] = {}  # machine_id -> incident id
        self.lock = threading.RLock()

    def _config(self, incident_id: str) -> dict:
        return {"configurable": {"thread_id": incident_id}, "callbacks": graph_callbacks(),
                "metadata": {"langfuse_session_id": incident_id}, "run_name": "incident"}

    def ingest(self, reading: Reading) -> str | None:
        """Process one reading. Returns a new incident id when one is opened."""
        if reading.kind not in MACHINE_TYPES:
            log.warning("unknown machine kind %s", reading.kind)
            return None
        with self.lock:
            det = self.detectors.get(reading.machine_id)
            if det is None:
                det = self.detectors[reading.machine_id] = MachineDetector(reading.machine_id, reading.kind)
            self.last_seen[reading.machine_id] = {"kind": reading.kind, "seq": reading.seq,
                                                  "ts": reading.ts, "values": reading.values}
            incident = det.update(reading.seq, reading.ts, reading.values)
            if not incident:
                return None
            inc = asdict(incident)
            iid = self.store.add_incident(incident.machine_id, incident.kind, incident.opened_ts,
                                          {"incident": inc})
            self.open_incident[incident.machine_id] = iid
        # runs assess -> explain, then pauses at technician_review
        self.graph.invoke({"incident_id": iid, "incident": inc}, self._config(iid))
        flush()
        log.info("incident %s opened on %s", iid, incident.machine_id)
        return iid

    def pending_review(self, incident_id: str) -> dict | None:
        snap = self.graph.get_state({"configurable": {"thread_id": incident_id}})
        for task in snap.tasks:
            for intr in task.interrupts:
                return intr.value
        return None

    def review(self, incident_id: str, technician: str, approved: bool, fault_code: str | None = None,
               notes: str | None = None) -> dict:
        if self.pending_review(incident_id) is None:
            raise ValueError(f"incident {incident_id} is not waiting for review")
        decision = {"technician": technician, "approved": approved, "fault_code": fault_code, "notes": notes}
        out = self.graph.invoke(Command(resume=decision), self._config(incident_id))
        flush()
        inc = self.store.get_incident(incident_id)
        with self.lock:
            det = self.detectors.get(inc["machine_id"])
            if det:
                det.resolve()  # re-learn baselines after a repair or a false alarm
            self.open_incident.pop(inc["machine_id"], None)
        return {"status": out["status"], "ticket": out.get("ticket")}
