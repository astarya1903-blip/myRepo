"""The agent loop: classify → scope → gather evidence → answer.

    START ─► needs distillation? ─► distil ─► classify ─► scope ─► model ─┬► tools ─► model …
                   │ no                                   ▲             │ no tool calls
                   └──────────────────────────────────────┘             ├► rearm ─► model (once)
                                                                        └► END

`classify` is the router: the planner labels the topic once and the scope follows from the
label (agent/policy.py). `scope` is the one node that spends no model call: deterministic code
decides what the turn may touch, and the write gate (agent/write_gate.py) is the only thing
that can add a write. Caller identity rides in the RunnableConfig, never in a message.

Mechanics follow the Lesson 12 hardened graph; failures that leave an answer standing are
recorded in `degraded` instead of surfacing as prose nobody checks.
"""

from __future__ import annotations

from typing import Annotated, TypedDict

from langchain_core.messages import AIMessage, RemoveMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode

from agent.approvals import ApprovalStore, NullApprovalStore
from agent.context import (
    MAX_TOOL_ROUNDS,
    answer_messages,
    planner_messages,
    tool_rounds_this_turn,
    used_tool_this_turn,
)
from agent.memory import (
    ConversationMemory,
    distiller_messages,
    memory_is_safe,
    needs_distillation,
    render_memory,
)
from agent.policy import WRITE_TOOLS, TurnPlan, scope_of, select_tools
from agent.write_gate import released_writes
from novaops import llm
from novaops.llm import message_text
from novaops.schemas import CallerContext, Status


def add_notes(old: list | None, new: list | None) -> list:
    return (old or []) + (new or [])


class AgentState(TypedDict, total=False):
    messages: Annotated[list, add_messages]
    plan: dict                     # this turn's TurnPlan
    scope: str                     # maya | webex, derived from the intent
    loadout: list[str]             # tools visible to the model this turn
    released: list[str]            # writes the gate released this turn (empty in M2)
    rearmed: bool                  # fallback already used this turn?
    memory: dict                   # durable structured memory
    distilled_upto: int            # memory / history boundary
    degraded: Annotated[list[str], add_notes]  # what fell back, and how
    caller_employee_id: str
    caller_group: str
    request_id: str
    status: str                    # novaops.schemas.Status value


def safe_last_message(state: dict):
    messages = state.get("messages") or []
    return messages[-1] if messages else None


def caller_of(config: RunnableConfig) -> CallerContext:
    conf = config.get("configurable", {})
    return CallerContext(
        employee_id=conf.get("caller_employee_id", ""),
        user_group=conf.get("caller_group", "UG_REGULAR"),
    )


def build_graph(
    tools: list,
    *,
    checkpointer,
    approvals: ApprovalStore | None = None,
    model_factory=llm.get_model,
    callbacks: list | None = None,
):
    approvals = approvals or NullApprovalStore()
    base_model = model_factory()
    by_name = {t.name: t for t in tools}
    catalogue = sorted(by_name)
    planner = model_factory().with_structured_output(TurnPlan, include_raw=True)
    distiller = model_factory().with_structured_output(ConversationMemory, include_raw=True)
    bound_cache: dict[tuple, object] = {}

    def model_for(names: list[str]):
        key = tuple(sorted(names))
        if key not in bound_cache:
            bound_cache[key] = base_model.bind_tools([by_name[n] for n in key]) if key else base_model
        return bound_cache[key]

    # ---- distil: bounded history ---------------------------------------------------
    async def distil(state: AgentState) -> dict:
        try:
            updated = await llm.parse_with_repair(distiller, distiller_messages(state), ConversationMemory)
        except Exception as exc:  # the safe failure is Lesson 10 stage-2 cost: raw history kept
            return {"degraded": [f"distil: {type(exc).__name__}"]}
        if not memory_is_safe(state.get("memory") or {}, updated):
            return {"degraded": ["distil: memory rejected (would drop a constraint)"]}
        return {"memory": updated.model_dump(), "distilled_upto": len(state["messages"])}

    # ---- classify: the router -------------------------------------------------------
    async def classify(state: AgentState, config: RunnableConfig) -> dict:
        caller = caller_of(config)
        update: dict = {
            "caller_employee_id": caller.employee_id,
            "caller_group": caller.user_group,
            "request_id": config.get("configurable", {}).get("request_id", ""),
            "status": Status.pending.value,
        }
        try:
            plan = await llm.parse_with_repair(
                planner, planner_messages(state, catalogue, render_memory(state.get("memory"))), TurnPlan
            )
        except Exception as exc:
            # Fail open on reads, closed on the write: `other` is every read and nothing else.
            plan = TurnPlan(current_intent="other", requires_tools=True)
            update["degraded"] = [f"classify: {type(exc).__name__}"]
        update["plan"] = plan.model_dump()
        return update

    # ---- scope: deterministic, no model call ---------------------------------------
    async def scope(state: AgentState, config: RunnableConfig) -> dict:
        # async so it runs on the event-loop thread: the approval store's SQLite connection is not thread-safe
        plan = TurnPlan(**state["plan"])
        thread_id = config.get("configurable", {}).get("thread_id", "")
        released = released_writes(plan, caller_of(config), approvals, thread_id)
        loadout = select_tools(plan, catalogue, released)
        return {
            "scope": scope_of(plan),
            "released": sorted(released),
            "loadout": loadout,
            "rearmed": False,
        }

    # ---- model: gather evidence / answer -------------------------------------------
    async def model(state: AgentState) -> dict:
        plan = TurnPlan(**state["plan"])
        loadout = list(state.get("loadout") or [])
        spent = tool_rounds_this_turn(state["messages"]) >= MAX_TOOL_ROUNDS
        update: dict = {}
        if spent and loadout:
            loadout = []  # take the schemas away: with nothing bound the loop cannot continue
            update["degraded"] = [f"model: tool budget of {MAX_TOOL_ROUNDS} rounds spent"]
        try:
            response = await llm.call_with_retry(model_for(loadout), answer_messages(state, plan, loadout, spent))
            if spent and getattr(response, "tool_calls", None):
                # Nothing is bound, so this call cannot be served. Strip it: the bound is enforced by
                # the graph, not by trusting the model to stop asking.
                response = AIMessage(
                    content=message_text(response) or (
                        "I could not complete the lookup within this turn's tool budget. "
                        "Here is what I established so far; the rest could not be confirmed."
                    ),
                    id=response.id,
                )
                update["degraded"] = update.get("degraded", []) + ["model: tool call after budget spent, dropped"]
        except Exception as exc:
            response = AIMessage(
                content="I could not complete this request right now; the model service is unavailable. "
                        "Nothing was changed. Please try again shortly."
            )
            update["degraded"] = update.get("degraded", []) + [f"model: {type(exc).__name__}"]
            update["status"] = Status.failed.value
        update["messages"] = [response]
        return update

    def rearm(state: AgentState) -> dict:
        """Loadout was too narrow: every READ comes back; a write only if this turn already had it."""
        allowed = [n for n in catalogue if n not in WRITE_TOOLS or n in state["loadout"]]
        return {
            "loadout": allowed,
            "rearmed": True,
            "degraded": ["rearm: planner loadout missed the needed lookup"],
            "messages": [RemoveMessage(id=state["messages"][-1].id)],
        }

    def finish(state: AgentState) -> dict:
        if state.get("status") == Status.failed.value:
            return {}
        return {"status": Status.completed.value}

    def route(state: AgentState) -> str:
        last = safe_last_message(state)
        if last is not None and getattr(last, "tool_calls", None):
            return "tools"
        if state.get("status") == Status.failed.value:
            return "finish"
        plan = TurnPlan(**state["plan"])
        missed = plan.requires_tools and not state.get("rearmed") and not used_tool_this_turn(state["messages"])
        return "rearm" if missed else "finish"

    graph = StateGraph(AgentState)
    graph.add_node("distil", distil)
    graph.add_node("classify", classify)
    graph.add_node("scope", scope)
    graph.add_node("model", model)
    graph.add_node("rearm", rearm)
    graph.add_node("tools", ToolNode(tools, handle_tool_errors=True))
    graph.add_node("finish", finish)

    graph.add_conditional_edges(
        START, lambda s: "distil" if needs_distillation(s) else "classify",
        {"distil": "distil", "classify": "classify"},
    )
    graph.add_edge("distil", "classify")
    graph.add_edge("classify", "scope")
    graph.add_edge("scope", "model")
    graph.add_conditional_edges("model", route, {"tools": "tools", "rearm": "rearm", "finish": "finish"})
    graph.add_edge("rearm", "model")
    graph.add_edge("tools", "model")
    graph.add_edge("finish", END)

    app = graph.compile(checkpointer=checkpointer)
    if callbacks:
        app = app.with_config({"callbacks": callbacks})
    return app
