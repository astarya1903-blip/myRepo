"""Recorded approvals: the only thing the write gate answers to.

An approval is a ROW, written by application code after a human decided, keyed to the
conversation it belongs to. The model never writes one and never reads one; the gate does.
Milestone 2 ships the lookup side so the gate is real and closed; `record()` arrives with
the approval pause in Milestone 4 and is the only way a row can appear.

This is an application table (`approval_records`), separate from the dataset's own
`approvals` table, which is business data about NovaOps' request process.
"""

from __future__ import annotations

import sqlite3
from typing import Protocol

from pydantic import BaseModel


class ApprovalRecord(BaseModel):
    approval_id: str
    thread_id: str
    request_key: str          # idempotency key of the action being approved (M4)
    action: str               # the write tool this approval releases, e.g. create_access_request
    approver_id: str
    decision: str             # approved | rejected
    created_at: str

    @property
    def approved(self) -> bool:
        return self.decision == "approved"


class ApprovalStore(Protocol):
    def find(self, thread_id: str, action: str) -> ApprovalRecord | None: ...


class NullApprovalStore:
    """No approvals exist. The gate stays closed. Used in tests and as the M2 default."""

    def find(self, thread_id: str, action: str) -> ApprovalRecord | None:
        return None


class SqliteApprovalStore:
    SCHEMA = (
        "CREATE TABLE IF NOT EXISTS approval_records ("
        " approval_id TEXT PRIMARY KEY, thread_id TEXT NOT NULL, request_key TEXT NOT NULL,"
        " action TEXT NOT NULL, approver_id TEXT NOT NULL, decision TEXT NOT NULL,"
        " created_at TEXT NOT NULL)"
    )

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        conn.execute(self.SCHEMA)
        conn.commit()

    def find(self, thread_id: str, action: str) -> ApprovalRecord | None:
        row = self.conn.execute(
            "SELECT * FROM approval_records WHERE thread_id = ? AND action = ? "
            "ORDER BY created_at DESC LIMIT 1",
            (thread_id, action),
        ).fetchone()
        return ApprovalRecord(**dict(row)) if row else None
