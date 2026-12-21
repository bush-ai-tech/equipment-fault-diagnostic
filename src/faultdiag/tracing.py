"""Optional Langfuse tracing.

Tracing turns on when LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY are set
(LANGFUSE_HOST for self-hosted). Without them everything runs untraced.
"""

from __future__ import annotations

import functools
import logging
import os

log = logging.getLogger(__name__)


def enabled() -> bool:
    return bool(os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"))


def graph_callbacks() -> list:
    """LangChain/LangGraph callback handler that sends each graph run to Langfuse."""
    if not enabled():
        return []
    try:
        from langfuse.langchain import CallbackHandler

        return [CallbackHandler()]
    except Exception as exc:  # pragma: no cover - optional dependency problems
        log.warning("Langfuse disabled: %s", exc)
        return []


def observe(name: str):
    """Langfuse @observe when configured, otherwise a no-op decorator."""

    def deco(fn):
        if not enabled():
            return fn
        try:
            from langfuse import observe as lf_observe

            return lf_observe(name=name)(fn)
        except Exception:  # pragma: no cover
            return fn

    return deco


def flush() -> None:
    if enabled():
        try:
            from langfuse import get_client

            get_client().flush()
        except Exception:  # pragma: no cover
            pass
