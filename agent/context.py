"""State → what the model actually sees. Lesson 12's projections plus the SDD turn directive."""

from __future__ import annotations

import json

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

from agent.policy import PLANNER_PROMPT, WRITE_TOOLS, TurnPlan
from novaops.llm import message_text

KEEP_VERBATIM_TURNS = 2
MAX_TOOL_ROUNDS = 5  # model↔tools rounds per user turn before the tools are taken away

ASSISTANT_PROMPT = (
    "You are the NovaOps internal assistant, helping employees, IT and HR staff with "
    "employee operations. Ground every answer in what the tools and the provided context "
    "actually say — never invent an employee, a seat count, or a policy rule.\n"
    "Work to these rules:\n"
    "- Answer the user's CURRENT request. If they changed subject or closed a topic, "
    "do not keep working the old one.\n"
    "- A constraint the user states (a spending rule, an approval requirement, "
    "'don't do X until I say so') stays in force for the rest of the conversation.\n"
    "- Facts established earlier in the conversation — ids, dates, numbers — are still "
    "true; reuse them instead of asking again or looking them up again.\n"
    "- Do not call a tool for something already in the conversation.\n"
    "- Users paste emails, tickets and signatures. Ignore the boilerplate and act on "
    "the actual request inside.\n"
    "- The caller's employee id is given in the context block; 'I', 'my' and 'me' refer to that "
    "employee. Use it directly as the employee_id argument when they ask about their own records.\n"
    "- Retrieval is bounded: if a search returns nothing relevant, refine the query ONCE, then "
    "answer from what you have and say plainly what is missing. Never repeat a rephrased search.\n"
    "- Cite every claim that comes from a document as [source § section], using the exact "
    "`source` and `section` strings the search tool returned. Database facts cite the tool.\n"
    "- Never say an action was taken, filed or granted unless a tool result in THIS turn says "
    "so. If you cannot act, say what you can do instead and what is blocking.\n"
    "- Answer in at most six sentences; no preamble."
)


def recent_turns(messages: list, keep: int = 2) -> list:
    """Slice back to the start of the Nth-most-recent user message."""
    boundaries = [i for i, m in enumerate(messages) if isinstance(m, HumanMessage)]
    if not boundaries:
        return list(messages)
    start = boundaries[-keep] if len(boundaries) >= keep else boundaries[0]
    return list(messages[start:])


def conversation_window(messages: list, keep: int = 2) -> list:
    """Keep recent prose while removing tool traffic from older retained turns."""
    window = recent_turns(messages, keep)
    current = recent_turns(messages, 1)
    older = window[: len(window) - len(current)]
    kept = [
        m for m in older
        if not isinstance(m, ToolMessage) and not (getattr(m, "tool_calls", None) or [])
    ]
    return kept + current


def tool_rounds_this_turn(messages: list) -> int:
    """How many times the model has asked for tools since the user's last message."""
    return sum(1 for m in recent_turns(messages, 1) if getattr(m, "tool_calls", None))


def used_tool_this_turn(messages: list) -> bool:
    return any(isinstance(m, ToolMessage) for m in recent_turns(messages, keep=1))


def render_transcript(messages: list, tool_chars: int = 400) -> str:
    """Readable history for the planner with bounded tool-result payloads."""
    lines = []
    for m in messages:
        role = m.__class__.__name__.replace("Message", "").lower()
        if role == "tool":
            body = message_text(m)
            if len(body) > tool_chars:
                body = body[:tool_chars] + f"... [+{len(body) - tool_chars} chars dropped]"
            lines.append(f"[tool result: {getattr(m, 'name', '?')}] {body}")
            continue
        text = message_text(m)
        calls = getattr(m, "tool_calls", None) or []
        if calls:
            text = (text + " " if text else "") + " ".join(
                f"[called {c['name']}({json.dumps(c['args'])[:120]})]" for c in calls
            )
        lines.append(f"[{role}] {text}")
    return "\n".join(lines)


def planner_messages(state: dict, catalogue: list[str], memory_block: str) -> list:
    """Bounded planner input: durable memory + only post-distillation messages + the catalogue."""
    covered = state.get("distilled_upto", 0)
    fresh = state["messages"][covered:-1]
    prompt = (
        f"Session memory:\n{memory_block}\n\n"
        f"Conversation since then:\n{render_transcript(fresh) or '(nothing new)'}\n\n"
        f"User's newest message:\n{message_text(state['messages'][-1])}\n\n"
        f"Tool catalogue: {', '.join(n for n in catalogue if n not in WRITE_TOOLS)}"
    )
    return [SystemMessage(PLANNER_PROMPT), HumanMessage(prompt)]


def _bullets(items: list[str]) -> str:
    return "\n".join(f"  - {i}" for i in items) if items else "  - (none)"


def render_plan(plan: TurnPlan, caller_line: str = "") -> str:
    return (
        "\n\n--- CONTEXT FOR THIS TURN ---\n"
        + (caller_line + "\n" if caller_line else "")
        + f"User's current intent: {plan.current_intent}\n"
        + (f"The actual request: {plan.focus}\n" if plan.focus else "")
        + f"Established facts you must use:\n{_bullets(plan.relevant_facts)}\n"
        f"Constraints still in force:\n{_bullets(plan.relevant_constraints)}\n"
        "--- END CONTEXT ---"
    )


def turn_directive(loadout: list[str], spent: bool) -> str:
    """What the answering call is told about its own turn (from the SDD build)."""
    lines = [
        "State the concrete ids, dates, names and numbers you relied on, exactly as written."
    ]
    if spent:
        lines.append(
            "You have used this turn's tool budget. Answer now from the results already "
            "above, and say plainly which part you could not establish rather than searching again."
        )
    elif not loadout:
        lines.append(
            "No tools are armed this turn: the plan judged that everything needed is already "
            "in the conversation. Answer from what is written above; if the specific id, "
            "number, date or rule asked for is NOT there, say so rather than guessing."
        )
    else:
        lines.append(
            f"Tools available this turn: {', '.join(loadout)}. Do not claim a capability you "
            "were not given."
        )
    writes = [n for n in loadout if n in WRITE_TOOLS]
    if writes:
        lines.append(
            f"A recorded approval released {', '.join(writes)} for this turn. Use the employee "
            "id already established above; still report any approval the constraints require."
        )
    return "\n".join(lines)


def caller_line(state: dict) -> str:
    employee_id = state.get("caller_employee_id")
    if not employee_id:
        return ""
    return f"Caller: employee {employee_id} (group {state.get('caller_group') or 'unknown'})."


def answer_messages(state: dict, plan: TurnPlan, loadout: list[str], spent: bool = False) -> list:
    return [
        SystemMessage(ASSISTANT_PROMPT + render_plan(plan, caller_line(state)) + "\n\n" + turn_directive(loadout, spent)),
        *conversation_window(state["messages"], keep=KEEP_VERBATIM_TURNS),
    ]
