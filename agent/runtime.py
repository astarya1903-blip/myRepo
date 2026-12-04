"""Owns the pieces with a lifetime: the durable checkpointer, the MCP connection, the graph.

    async with AgentRuntime() as rt:
        result = await rt.run_turn("thread-1", CallerContext("E010", "UG_REGULAR"), "Can I ...?")

One thread per conversation; the SQLite checkpointer means a thread resumes in a new process.
"""

from __future__ import annotations

import sqlite3
import uuid
from pathlib import Path

from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from pydantic import BaseModel, Field

from agent import tracing
from agent.approvals import ApprovalStore, SqliteApprovalStore
from agent.context import recent_turns
from agent.graph import build_graph
from agent.tools import load_tools
from novaops import config, llm
from novaops.llm import message_text
from novaops.schemas import CallerContext

RECURSION_LIMIT = 20  # classify + scope (+distil) + MAX_TOOL_ROUNDS × (model + tools) + rearm + finish


class TurnResult(BaseModel):
    answer: str
    intent: str
    scope: str
    loadout: list[str]
    tools_called: list[dict] = Field(default_factory=list)
    degraded: list[str] = Field(default_factory=list)
    status: str
    request_id: str
    thread_id: str


def make_config(thread_id: str, caller: CallerContext, request_id: str | None = None) -> RunnableConfig:
    return {
        "configurable": {
            "thread_id": thread_id,
            "caller_employee_id": caller.employee_id,
            "caller_group": caller.user_group,
            "request_id": request_id or uuid.uuid4().hex[:12],
        },
        "recursion_limit": RECURSION_LIMIT,
    }


class AgentRuntime:
    def __init__(
        self,
        *,
        checkpoint_path: str | Path | None = None,
        approvals: ApprovalStore | None = None,
        tools: list | None = None,
        model_factory=llm.get_model,
        mcp_url: str | None = None,
    ):
        self.checkpoint_path = str(checkpoint_path or config.CHECKPOINT_PATH)
        self._approvals = approvals
        self._tools = tools
        self._model_factory = model_factory
        self._mcp_url = mcp_url
        self._saver_cm = None
        self._approval_conn: sqlite3.Connection | None = None
        self.app = None
        self.tools: list = []

    async def __aenter__(self) -> "AgentRuntime":
        if self.checkpoint_path != ":memory:":
            Path(self.checkpoint_path).parent.mkdir(parents=True, exist_ok=True)
        self._saver_cm = AsyncSqliteSaver.from_conn_string(self.checkpoint_path)
        saver = await self._saver_cm.__aenter__()
        if self._approvals is None:
            self._approval_conn = sqlite3.connect(str(config.DB_PATH), check_same_thread=False)
            self._approval_conn.row_factory = sqlite3.Row
            self._approvals = SqliteApprovalStore(self._approval_conn)
        self.tools = self._tools if self._tools is not None else await load_tools(self._mcp_url)
        self.app = build_graph(
            self.tools, checkpointer=saver, approvals=self._approvals,
            model_factory=self._model_factory, callbacks=tracing.callbacks(),
        )
        return self

    async def __aexit__(self, *exc):
        if self._approval_conn is not None:
            self._approval_conn.close()
        if self._saver_cm is not None:
            await self._saver_cm.__aexit__(*exc)

    async def run_turn(self, thread_id: str, caller: CallerContext, message: str,
                       request_id: str | None = None) -> TurnResult:
        cfg = make_config(thread_id, caller, request_id)
        state = await self.app.ainvoke({"messages": [HumanMessage(message)]}, config=cfg)
        this_turn = recent_turns(state["messages"], keep=1)
        tools_called = [
            {"name": c["name"], "args": c["args"]}
            for m in this_turn if isinstance(m, AIMessage)
            for c in (m.tool_calls or [])
        ]
        last = state["messages"][-1]
        return TurnResult(
            answer=message_text(last),
            intent=state["plan"]["current_intent"],
            scope=state["scope"],
            loadout=list(state.get("loadout") or []),
            tools_called=tools_called,
            degraded=list(state.get("degraded") or []),
            status=state.get("status", ""),
            request_id=cfg["configurable"]["request_id"],
            thread_id=thread_id,
        )

    async def get_state(self, thread_id: str, caller: CallerContext | None = None):
        cfg = make_config(thread_id, caller or CallerContext(employee_id="", user_group=""))
        snapshot = await self.app.aget_state(cfg)
        return snapshot.values
