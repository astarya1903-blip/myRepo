"""NovaOps MCP server — the tool boundary. Run: python -m mcp_server.server

Fifteen tools over three backends: the policy files, the per-collection FAISS indexes, and
the SQLite database. The agent discovers them over streamable-http at config.MCP_SERVER_URL
and never imports this package.
"""

from __future__ import annotations

from novaops import config
from mcp_server import tools_read, tools_search, tools_write  # noqa: F401  (registration)
from mcp_server.app import conn, mcp, retriever


def tool_names() -> list[str]:
    return sorted(t.name for t in mcp._tool_manager.list_tools())


def main() -> None:
    c = conn()
    print(f"database: {config.DB_PATH} ({c.execute('SELECT count(*) FROM employees').fetchone()[0]} employees)")
    counts = retriever().warm()
    print("indexes:", ", ".join(f"{k}={v}" for k, v in counts.items()))
    print(f"{len(tool_names())} tools: {', '.join(tool_names())}")
    print(f"NovaOps MCP server → {config.MCP_SERVER_URL}  (Ctrl-C to stop)")
    mcp.run(transport="streamable-http")


if __name__ == "__main__":
    main()
