"""Tool discovery over MCP, with caller identity injected by the application.

Caller identity is an application input (spec §6.6), so the model must never be the one
supplying `caller_employee_id` to `search_documents`. Two moves make that true:

  hide_caller_arg()  removes the argument from the JSON schema the model is shown, so it
                     cannot be asked for and cannot be guessed;
  inject_caller()    a langchain-mcp-adapters interceptor that, at call time, reads the
                     caller from the graph's RunnableConfig (which ToolNode hands to every
                     tool as `runtime`) and writes it into the MCP request — overriding
                     anything the model smuggled in, and failing closed when none is set.

Verified against langchain-mcp-adapters 0.3.2 / langgraph 1.2.25: the adapter's tool takes an
injected `runtime` argument that ToolNode fills with a ToolRuntime carrying `.config`.
"""

from __future__ import annotations

import copy

from langchain_core.tools import ToolException
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.interceptors import MCPToolCallRequest

from novaops import config

CALLER_ARG = "caller_employee_id"

# Names of tools whose original schema asked for the caller. Filled by hide_caller_arg().
CALLER_SCOPED_TOOLS: set[str] = set()


def caller_from_runtime(runtime) -> str | None:
    cfg = getattr(runtime, "config", None) or {}
    return (cfg.get("configurable") or {}).get(CALLER_ARG)


async def inject_caller(request: MCPToolCallRequest, handler):
    """Interceptor: the caller comes from config, never from the model's arguments."""
    if request.name not in CALLER_SCOPED_TOOLS and CALLER_ARG not in request.args:
        return await handler(request)
    caller = caller_from_runtime(request.runtime)
    if not caller:
        # No null, no guess: a caller-scoped read without a caller is a permission failure.
        raise ToolException(
            f"{request.name}: caller context missing from the run config; refusing the call"
        )
    args = {**request.args, CALLER_ARG: caller}
    return await handler(request.override(args=args))


def hide_caller_arg(tools: list) -> list:
    """Strip `caller_employee_id` from every tool schema the model will see."""
    for tool in tools:
        schema = getattr(tool, "args_schema", None)
        if not isinstance(schema, dict):
            continue
        props = schema.get("properties") or {}
        if CALLER_ARG not in props:
            continue
        new = copy.deepcopy(schema)
        new["properties"].pop(CALLER_ARG, None)
        if CALLER_ARG in (new.get("required") or []):
            new["required"] = [r for r in new["required"] if r != CALLER_ARG]
        tool.args_schema = new
        CALLER_SCOPED_TOOLS.add(tool.name)
    return tools


async def load_tools(url: str | None = None) -> list:
    """Discover the server's tools. No try/except on purpose: an unreachable server must
    stop startup, not shrink the agent into one that answers with no tools and full confidence."""
    client = MultiServerMCPClient(
        {"novaops": {"url": url or config.MCP_SERVER_URL, "transport": "streamable_http"}},
        tool_interceptors=[inject_caller],
    )
    return hide_caller_arg(await client.get_tools())
