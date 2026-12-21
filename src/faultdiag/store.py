"""SQLite storage for incidents and maintenance tickets."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid

SCHEMA = """
CREATE TABLE IF NOT EXISTS incidents (
    id TEXT PRIMARY KEY,
    machine_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    opened_ts REAL NOT NULL,
    status TEXT NOT NULL,           -- awaiting_technician | ticket_created | dismissed
    top_fault TEXT,
    payload TEXT NOT NULL           -- evidence, candidates, message (JSON)
);
CREATE TABLE IF NOT EXISTS tickets (
    id TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL UNIQUE REFERENCES incidents(id),
    machine_id TEXT NOT NULL,
    fault_code TEXT NOT NULL,
    title TEXT NOT NULL,
    priority TEXT NOT NULL,
    checks TEXT NOT NULL,
    technician TEXT NOT NULL,
    notes TEXT,
    created_ts REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS reviews (
    incident_id TEXT PRIMARY KEY REFERENCES incidents(id),
    technician TEXT NOT NULL,
    approved INTEGER NOT NULL,
    confirmed_fault TEXT,
    notes TEXT,
    reviewed_ts REAL NOT NULL
);
"""


class Store:
    def __init__(self, path: str = ":memory:"):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.conn.executescript(SCHEMA)

    # incidents
    def add_incident(self, machine_id: str, kind: str, opened_ts: float, payload: dict) -> str:
        iid = "INC-" + uuid.uuid4().hex[:8].upper()
        with self.lock, self.conn:
            self.conn.execute(
                "INSERT INTO incidents VALUES (?,?,?,?,?,?,?)",
                (iid, machine_id, kind, opened_ts, "new", None, json.dumps(payload)),
            )
        return iid

    def update_incident(self, iid: str, *, status: str | None = None, top_fault: str | None = None,
                        payload: dict | None = None) -> None:
        with self.lock, self.conn:
            if status:
                self.conn.execute("UPDATE incidents SET status=? WHERE id=?", (status, iid))
            if top_fault:
                self.conn.execute("UPDATE incidents SET top_fault=? WHERE id=?", (top_fault, iid))
            if payload is not None:
                self.conn.execute("UPDATE incidents SET payload=? WHERE id=?", (json.dumps(payload), iid))

    def get_incident(self, iid: str) -> dict | None:
        with self.lock:
            row = self.conn.execute("SELECT * FROM incidents WHERE id=?", (iid,)).fetchone()
        return self._incident(row) if row else None

    def list_incidents(self, status: str | None = None) -> list[dict]:
        q, args = "SELECT * FROM incidents", ()
        if status:
            q, args = q + " WHERE status=?", (status,)
        with self.lock:
            rows = self.conn.execute(q + " ORDER BY opened_ts DESC", args).fetchall()
        return [self._incident(r) for r in rows]

    @staticmethod
    def _incident(row: sqlite3.Row) -> dict:
        d = dict(row)
        d.update(json.loads(d.pop("payload")))
        return d

    # reviews and tickets
    def add_review(self, iid: str, technician: str, approved: bool, confirmed_fault: str | None,
                   notes: str | None) -> None:
        with self.lock, self.conn:
            self.conn.execute("INSERT INTO reviews VALUES (?,?,?,?,?,?)",
                              (iid, technician, int(approved), confirmed_fault, notes, time.time()))

    def add_ticket(self, incident_id: str, machine_id: str, fault_code: str, title: str, priority: str,
                   checks: list[str], technician: str, notes: str | None) -> dict:
        tid = "WO-" + uuid.uuid4().hex[:8].upper()
        row = (tid, incident_id, machine_id, fault_code, title, priority, json.dumps(checks), technician,
               notes, time.time())
        with self.lock, self.conn:
            self.conn.execute("INSERT INTO tickets VALUES (?,?,?,?,?,?,?,?,?,?)", row)
        return self.get_ticket(tid)

    def get_ticket(self, tid: str) -> dict | None:
        with self.lock:
            row = self.conn.execute("SELECT * FROM tickets WHERE id=?", (tid,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["checks"] = json.loads(d["checks"])
        return d

    def list_tickets(self) -> list[dict]:
        with self.lock:
            ids = [r[0] for r in self.conn.execute("SELECT id FROM tickets ORDER BY created_ts DESC")]
        return [self.get_ticket(i) for i in ids]
