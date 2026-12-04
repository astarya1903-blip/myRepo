"""Who may see what. Derived from the data, never from a string the caller supplies.

The spec's rule (§12): a caller is a manager when some employee's manager_id is their id.
user_group cannot be used: Yael Romano (E018) is a Customer Success Director on UG_REGULAR
and manages people. Unknown callers get the unrestricted audience only (fail closed).
"""

from __future__ import annotations

import sqlite3

PUBLIC = "all"
MANAGER = "manager"


def is_manager(conn: sqlite3.Connection, employee_id: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM employees WHERE manager_id = ? LIMIT 1", (employee_id,)
    ).fetchone() is not None


def audiences_for(conn: sqlite3.Connection, employee_id: str) -> frozenset[str]:
    """The set of document audiences this caller may retrieve from."""
    if is_manager(conn, employee_id):
        return frozenset({PUBLIC, MANAGER})
    return frozenset({PUBLIC})
