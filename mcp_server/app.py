"""The FastMCP instance and the server-side state the tools share.

Tools are registered onto `mcp` by the tools_* modules; `server.py` imports them and runs.
State is created lazily so importing the server (for tests, for tool listing) touches
neither the database file nor Bedrock.
"""

from __future__ import annotations

import sqlite3

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.server import Settings as _FastMCPSettings

from novaops import config, db

# FastMCP's settings model has a forward reference pydantic-settings 2.15+ warns about on
# every construction; resolving it once silences the warning without suppressing anything.
_FastMCPSettings.model_rebuild()

mcp = FastMCP("novaops", host="127.0.0.1", port=9877)

_conn: sqlite3.Connection | None = None
_retriever = None


def conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        _conn = db.connect(config.DB_PATH)
        db.ensure_seeded(_conn)
    return _conn


def retriever():
    global _retriever
    if _retriever is None:
        from novaops import llm
        from retrieval.search import Retriever

        _retriever = Retriever(llm.embed_texts, config.INDEX_DIR)
    return _retriever


def reset_state(connection: sqlite3.Connection | None = None, retr=None) -> None:
    """Test seam: inject an in-memory DB and a fake-embedder retriever."""
    global _conn, _retriever
    _conn, _retriever = connection, retr
