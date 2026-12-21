"""LangGraph workflow for one incident.

    assess -> explain -> technician_review --approved--> create_ticket -> END
                                          \\-rejected--> dismiss ------> END

``technician_review`` calls ``interrupt()``: the graph stops and its state is saved by
the checkpointer until a technician answers through the API. ``create_ticket`` is the
only node that writes a maintenance ticket, and it is reachable only after approval.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from .diagnosis import rank_faults
from .detector import Incident, SensorEvidence
from .explain import explain
from .machines import MACHINE_TYPES, SENSOR_STUCK
from .store import Store

PRIORITY = {"critical": "P1", "high": "P2", "medium": "P3", "low": "P4"}


class IncidentState(TypedDict, total=False):
    incident_id: str
    incident: dict
    candidates: list[dict]
    message: str
    message_source: str
    review: dict
    ticket: dict | None
    status: str


def _to_incident(d: dict) -> Incident:
    ev = [SensorEvidence(**e) for e in d["evidence"]]
    return Incident(**{**d, "evidence": ev})


def _signature(kind: str, code: str):
    for f in MACHINE_TYPES[kind].faults + (SENSOR_STUCK,):
        if f.code == code:
            return f
    return None


def build_graph(store: Store, checkpointer: Any):
    def assess(state: IncidentState) -> IncidentState:
        cands = [asdict(c) for c in rank_faults(_to_incident(state["incident"]))]
        return {"candidates": cands, "status": "assessed"}

    def explain_node(state: IncidentState) -> IncidentState:
        msg, source = explain(state["incident"], state["candidates"])
        iid = state["incident_id"]
        top = state["candidates"][0]["code"] if state["candidates"] else None
        store.update_incident(iid, status="awaiting_technician", top_fault=top, payload={
            "incident": state["incident"], "candidates": state["candidates"],
            "message": msg, "message_source": source,
        })
        return {"message": msg, "message_source": source, "status": "awaiting_technician"}

    def technician_review(state: IncidentState) -> IncidentState:
        decision = interrupt({
            "incident_id": state["incident_id"],
            "message": state["message"],
            "candidates": [{k: c[k] for k in ("code", "title", "confidence")} for c in state["candidates"][:3]],
            "question": "Approve maintenance ticket? Optionally correct the fault code.",
        })
        return {"review": decision}

    def route(state: IncidentState) -> Literal["create_ticket", "dismiss"]:
        return "create_ticket" if state["review"].get("approved") else "dismiss"

    def create_ticket(state: IncidentState) -> IncidentState:
        r, inc = state["review"], state["incident"]
        code = r.get("fault_code") or (state["candidates"][0]["code"] if state["candidates"] else "unknown")
        sig = _signature(inc["kind"], code)
        store.add_review(state["incident_id"], r["technician"], True, code, r.get("notes"))
        ticket = store.add_ticket(
            incident_id=state["incident_id"], machine_id=inc["machine_id"], fault_code=code,
            title=f"{inc['machine_id']}: {sig.title if sig else 'Investigate abnormal readings'}",
            priority=PRIORITY.get(sig.severity if sig else "medium", "P3"),
            checks=list(sig.checks) if sig else [], technician=r["technician"], notes=r.get("notes"),
        )
        store.update_incident(state["incident_id"], status="ticket_created")
        return {"ticket": ticket, "status": "ticket_created"}

    def dismiss(state: IncidentState) -> IncidentState:
        r = state["review"]
        store.add_review(state["incident_id"], r["technician"], False, r.get("fault_code"), r.get("notes"))
        store.update_incident(state["incident_id"], status="dismissed")
        return {"ticket": None, "status": "dismissed"}

    g = StateGraph(IncidentState)
    g.add_node("assess", assess)
    g.add_node("explain", explain_node)
    g.add_node("technician_review", technician_review)
    g.add_node("create_ticket", create_ticket)
    g.add_node("dismiss", dismiss)
    g.add_edge(START, "assess")
    g.add_edge("assess", "explain")
    g.add_edge("explain", "technician_review")
    g.add_conditional_edges("technician_review", route)
    g.add_edge("create_ticket", END)
    g.add_edge("dismiss", END)
    return g.compile(checkpointer=checkpointer)
