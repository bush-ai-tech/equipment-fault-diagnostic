"""End-to-end check over a real MQTT broker.

Expects the API running (uvicorn faultdiag.api:app) and connected to the broker, and
the simulator publishing. Waits for incidents, checks that no ticket exists before a
technician answers, approves or rejects each one, and prints a report.

    python eval/e2e_mqtt.py --api http://localhost:8000 --expect 3
"""

from __future__ import annotations

import argparse
import json
import time

import httpx


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--api", default="http://localhost:8000")
    p.add_argument("--expect", type=int, default=3)
    p.add_argument("--timeout", type=float, default=180)
    p.add_argument("--reject", default="", help="comma-separated machine ids whose alert the technician rejects")
    args = p.parse_args()
    reject = set(filter(None, args.reject.split(",")))

    c = httpx.Client(base_url=args.api, timeout=30)
    deadline = time.time() + args.timeout
    incidents = []
    while time.time() < deadline:
        incidents = c.get("/incidents", params={"status": "awaiting_technician"}).json()
        if len(incidents) >= args.expect:
            break
        time.sleep(1)
    print(f"incidents awaiting technician: {len(incidents)}")
    tickets_before = len(c.get("/tickets").json())
    print(f"tickets before any technician review: {tickets_before}")

    report = []
    for inc in incidents:
        approve = inc["machine_id"] not in reject
        res = c.post(f"/incidents/{inc['id']}/review", json={
            "technician": "tech-01", "approved": approve,
            "notes": "confirmed on site" if approve else "planned test, not a fault"}).json()
        report.append({"incident": inc["id"], "machine": inc["machine_id"], "diagnosis": inc["top_fault"],
                       "approved": approve, "status": res["status"],
                       "ticket": (res.get("ticket") or {}).get("id")})
        print(f"\n--- {inc['id']} {inc['machine_id']} ---\n{inc['message']}")
    tickets_after = c.get("/tickets").json()
    print("\n" + json.dumps({"health": c.get("/health").json(), "reviews": report,
                             "tickets_before_review": tickets_before,
                             "tickets_after_review": len(tickets_after)}, indent=2))


if __name__ == "__main__":
    main()
