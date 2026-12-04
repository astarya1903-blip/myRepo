"""Durable structured memory: what survives when the messages do not (Lesson 10 stage 3,
Lesson 12 hardening). Milestone 3 may add the SDD build's validator with salvage."""

from __future__ import annotations

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from agent.context import render_transcript

DISTIL_AFTER_MESSAGES = 12
DISTIL_AFTER_TOKENS = 2500


def estimate_tokens(text: str) -> int:
    """~4 chars/token: only used to decide WHEN to distil, so a real tokenizer is not needed."""
    return len(text) // 4


class ConversationMemory(BaseModel):
    """What survives when the messages do not."""

    current_intent: str = Field(description="What the session is about NOW.")
    important_facts: list[str] = Field(default_factory=list,
        description="Durable values later turns may need: ids, names, dates, numbers.")
    active_constraints: list[str] = Field(default_factory=list,
        description="Rules the user imposed that are STILL in force. Never drop one unless the user withdrew it.")
    decisions: list[str] = Field(default_factory=list,
        description="Conclusions reached and actions taken, including things closed.")
    unresolved_items: list[str] = Field(default_factory=list,
        description="Open questions and outstanding work. These must survive.")


DISTIL_PROMPT = (
    "You maintain the durable memory of a long support conversation.\n"
    "You are given the memory so far and the conversation since it was last updated. "
    "Return the UPDATED memory.\n\n"
    "Rules:\n"
    "- Carry every still-relevant item forward. This memory replaces the raw messages, "
    "so anything you omit is gone.\n"
    "- Keep concrete values (E001, 2026-08-01, 42 of 40 seats), not descriptions of them.\n"
    "- NEVER silently drop an active constraint. Move it to decisions only if the user "
    "explicitly withdrew or satisfied it.\n"
    "- Move a topic the user closed into decisions, and drop its raw detail.\n"
    "- unresolved_items must keep anything still outstanding.\n"
    "- Be compact. This is a working memory, not minutes."
)


def needs_distillation(state: dict) -> bool:
    fresh = state["messages"][state.get("distilled_upto", 0):]
    return (
        len(fresh) >= DISTIL_AFTER_MESSAGES
        or estimate_tokens(render_transcript(fresh)) >= DISTIL_AFTER_TOKENS
    )


def memory_is_safe(old: dict, new: ConversationMemory) -> bool:
    """Reject empty memory, or one that silently drops an active constraint.

    Compared by identity, not count: swapping one rule for another keeps the length. A
    constraint may leave only if a decision visibly records its withdrawal.
    """
    if not (new.important_facts or new.decisions or new.unresolved_items):
        return False
    return all(
        c in new.active_constraints or any(c in d for d in new.decisions)
        for c in old.get("active_constraints", [])
    )


def render_memory(memory: dict | None) -> str:
    if not memory:
        return "(nothing distilled yet)"
    m = ConversationMemory(**memory)

    def bullets(items):
        return "\n".join(f"  - {i}" for i in items) if items else "  - (none)"

    return (
        f"Session is about: {m.current_intent}\n"
        f"Established facts:\n{bullets(m.important_facts)}\n"
        f"Constraints in force:\n{bullets(m.active_constraints)}\n"
        f"Decisions made:\n{bullets(m.decisions)}\n"
        f"Still open:\n{bullets(m.unresolved_items)}"
    )


def distiller_messages(state: dict) -> list:
    covered = state.get("distilled_upto", 0)
    fresh = state["messages"][covered:]
    prompt = (
        f"Memory so far:\n{render_memory(state.get('memory'))}\n\n"
        f"Conversation since then:\n{render_transcript(fresh)}"
    )
    return [SystemMessage(DISTIL_PROMPT), HumanMessage(prompt)]
