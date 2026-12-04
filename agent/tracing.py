"""Langfuse binding. Milestone 2 only binds the callback; spans, metadata and the request id
that survives MCP calls and resumes are Milestone 5. A no-op without keys, so tests stay offline."""

from __future__ import annotations

import os


def enabled() -> bool:
    return bool(os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY"))


def callbacks() -> list:
    if not enabled():
        return []
    from langfuse.langchain import CallbackHandler

    return [CallbackHandler()]
