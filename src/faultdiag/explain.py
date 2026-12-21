"""Operator-facing explanation of an incident.

The fault ranking is deterministic (see diagnosis.py). Claude, when an API key is
configured, only rewrites the result into a short plain-language message for the
operator; it cannot change the ranking or create tickets. Without a key, a
template message is used, so the system works offline.
"""

from __future__ import annotations

import json
import logging
import os

from .config import settings
from .tracing import observe

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """You help plant operators respond to equipment alerts.
You get sensor evidence and a ranked list of likely faults produced by a rule engine.
Write a short message for the operator (max 120 words):
1. One sentence: what is abnormal, with the actual numbers.
2. The most likely fault and why, in plain words. If confidence is low, say so.
3. "Check first:" followed by the numbered checks of the top fault, in order.
Do not invent sensors, values or faults that are not in the input. Do not tell the
operator to start repairs; a technician must confirm before any maintenance ticket."""


def template_message(incident: dict, candidates: list[dict]) -> str:
    abnormal = [e for e in incident["evidence"] if e["direction"] or e["noisy"] or e["flat"] or e["limit_breach"]]
    parts = []
    for e in abnormal:
        if e["flat"]:
            parts.append(f"{e['sensor']} stuck at {e['current']:.2f} {e['unit']}")
        elif e["direction"]:
            parts.append(f"{e['sensor']} {e['direction']} to {e['current']:.2f} {e['unit']} (normal {e['baseline']:.2f})")
        elif e["noisy"]:
            parts.append(f"{e['sensor']} unstable ({e['noise_ratio']}x normal variation)")
        elif e["limit_breach"]:
            parts.append(f"{e['sensor']} past {e['limit_breach']} alarm limit at {e['current']:.2f} {e['unit']}")
    what = "; ".join(parts) or incident["trigger"]
    if not candidates:
        return (f"{incident['machine_id']}: unusual readings ({what}). No known fault pattern matches. "
                "Inspect the machine and confirm with a technician.")
    top = candidates[0]
    conf = "likely" if top["confidence"] >= 0.6 else "possible (low confidence)"
    level = "high" if top["confidence"] >= 0.85 else "medium" if top["confidence"] >= 0.6 else "low"
    checks = "\n".join(f"  {i}. {c}" for i, c in enumerate(top["checks"], 1))
    alt = f" Other possibility: {candidates[1]['title']}." if len(candidates) > 1 and candidates[1]["confidence"] >= 0.15 else ""
    return (f"{incident['machine_id']}: {what}.\n"
            f"{conf.capitalize()} cause: {top['title']} (confidence: {level}).{alt}\n"
            f"Check first:\n{checks}\n"
            "A technician must confirm before a maintenance ticket is created.")


def llm_available() -> bool:
    return settings.llm_enabled and bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"))


@observe("operator-explanation")
def explain(incident: dict, candidates: list[dict]) -> tuple[str, str]:
    """Return (message, source) where source is "llm" or "template"."""
    fallback = template_message(incident, candidates)
    if not llm_available():
        return fallback, "template"
    try:
        import anthropic

        client = anthropic.Anthropic()
        payload = {"incident": incident, "ranked_faults": candidates[:3]}
        resp = client.messages.create(
            model=settings.llm_model,
            max_tokens=2000,
            output_config={"effort": "low"},
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": json.dumps(payload, default=str)}],
        )
        if resp.stop_reason == "refusal":
            return fallback, "template"
        text = "".join(b.text for b in resp.content if b.type == "text").strip()
        return (text or fallback), ("llm" if text else "template")
    except Exception as exc:  # network, auth, rate limit: never block the alert
        log.warning("LLM explanation failed, using template: %s", exc)
        return fallback, "template"
