"""Caller identity is an application input: hidden from the model, injected from config, fail-closed."""

import json

from langchain_core.messages import AIMessage, ToolMessage
from langchain_mcp_adapters.tools import convert_mcp_tool_to_langchain_tool
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode
from mcp.types import CallToolResult, TextContent
from mcp.types import Tool as MCPTool

from agent.tools import CALLER_ARG, CALLER_SCOPED_TOOLS, hide_caller_arg, inject_caller
from tests.fakes import tool_call


class FakeSession:
    """Records what the MCP server would have received."""

    def __init__(self):
        self.calls: list[tuple[str, dict]] = []

    async def call_tool(self, name, args, progress_callback=None):
        self.calls.append((name, args))
        return CallToolResult(content=[TextContent(type="text", text=json.dumps(args))])


def make_tool(session):
    mcp_tool = MCPTool(
        name="search_documents",
        description="search",
        inputSchema={
            "type": "object",
            "properties": {"query": {"type": "string"}, CALLER_ARG: {"type": "string"}},
            "required": ["query", CALLER_ARG],
        },
    )
    tool = convert_mcp_tool_to_langchain_tool(session, mcp_tool, tool_interceptors=[inject_caller], server_name="novaops")
    return hide_caller_arg([tool])[0]


async def run_graph(tool, call: AIMessage, config):
    graph = StateGraph(MessagesState)
    graph.add_node("tools", ToolNode([tool], handle_tool_errors=True))
    graph.add_edge(START, "tools")
    graph.add_edge("tools", END)
    return await graph.compile().ainvoke({"messages": [call]}, config=config)


def test_the_model_never_sees_the_caller_argument():
    tool = make_tool(FakeSession())
    assert CALLER_ARG not in tool.args_schema["properties"]
    assert CALLER_ARG not in tool.args_schema.get("required", [])
    schema = tool.tool_call_schema
    schema = schema if isinstance(schema, dict) else schema.model_json_schema()
    assert CALLER_ARG not in schema["properties"]
    assert "search_documents" in CALLER_SCOPED_TOOLS


async def test_caller_is_injected_from_config():
    session = FakeSession()
    tool = make_tool(session)
    await run_graph(tool, tool_call("search_documents", {"query": "1:1s"}),
                    {"configurable": {"thread_id": "t", CALLER_ARG: "E018"}})
    assert session.calls == [("search_documents", {"query": "1:1s", CALLER_ARG: "E018"})]


async def test_a_model_supplied_caller_is_overwritten():
    session = FakeSession()
    tool = make_tool(session)
    await run_graph(tool, tool_call("search_documents", {"query": "1:1s", CALLER_ARG: "E006"}),
                    {"configurable": {"thread_id": "t", CALLER_ARG: "E001"}})
    assert session.calls[0][1][CALLER_ARG] == "E001"


async def test_missing_caller_fails_closed_not_null():
    session = FakeSession()
    tool = make_tool(session)
    out = await run_graph(tool, tool_call("search_documents", {"query": "1:1s"}), {"configurable": {"thread_id": "t"}})
    assert session.calls == []  # the server was never asked
    msg = out["messages"][-1]
    assert isinstance(msg, ToolMessage) and "caller context missing" in msg.content
