"""SQLite over the NovaOps dataset. The MCP server calls these functions; the agent never sees SQL.

Carried over from the Lesson 10 server (six reads + one write) and the Lesson 8 homework
(`create_ticket`), with three reads the workflows need and no lesson provided:
  list_access_requests()   so an existing request (AR001) is reused, not duplicated
  get_contract()           the seat-limit evidence behind a Webex blocker
  seat_assignment_status() the honest answer when there is no employee-to-seat table

Every function takes the connection explicitly. The server owns one file-backed connection
(config.DB_PATH); tests pass `connect(":memory:")`. `reseed()` is the harness's reset button:
schema.sql begins with DROP TABLE, so schema + seed is a clean rebuild.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from novaops import config

# Only non-sensitive profile columns (HR-only fields exist: notes, end_date, user_group).
EMPLOYEE_FIELDS = (
    "employee_id, full_name, email, role, department_id, "
    "manager_id, location, employment_type, status, start_date"
)

TICKET_CATEGORY_TEAMS = {
    "access": "IT",
    "hardware": "IT",
    "network": "IT",
    "security": "Security",
    "onboarding": "HR",
}


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    """Open the database. check_same_thread=False because FastMCP runs sync tools in a worker thread."""
    target = ":memory:" if path == ":memory:" else Path(path or config.DB_PATH)
    if target != ":memory:":
        target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def reseed(conn: sqlite3.Connection, database_dir: Path | None = None) -> None:
    """Rebuild every table from schema.sql + seed.sql. Run before each independent case."""
    d = database_dir or config.DATABASE_DIR
    conn.executescript((d / "schema.sql").read_text(encoding="utf-8"))
    conn.executescript((d / "seed.sql").read_text(encoding="utf-8"))
    conn.commit()


def is_seeded(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='employees'"
    ).fetchone()
    return bool(row) and conn.execute("SELECT count(*) FROM employees").fetchone()[0] > 0


def ensure_seeded(conn: sqlite3.Connection) -> bool:
    """Seed only when empty, so a server restart keeps writes (Milestone 4 relies on this)."""
    if is_seeded(conn):
        return False
    reseed(conn)
    return True


def _rows(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


# ----------------------------------------------------------------------------- reads (Lesson 10)


def get_employee(conn: sqlite3.Connection, query: str) -> list[dict]:
    """Look up employees by id, email, or (partial) name. Returns EVERY match: the seed
    has duplicate first names (two Daniels, two Mayas, two Saras) on purpose."""
    like = f"%{query}%"
    return _rows(
        conn,
        f"SELECT {EMPLOYEE_FIELDS} FROM employees "
        "WHERE employee_id = ? OR lower(email) = lower(?) OR lower(full_name) LIKE lower(?) "
        "ORDER BY full_name",
        (query, query, like),
    )


def check_software_subscription(conn: sqlite3.Connection, software: str) -> list[dict]:
    """Seat usage for a SaaS by software or vendor name, with the computed over_limit flag.
    annual_cost is included because approval thresholds are stated in money, not seats."""
    like = f"%{software}%"
    rows = _rows(
        conn,
        "SELECT sub.subscription_id, sub.contract_id, sys.system_id, sys.system_name, "
        "       v.vendor_name, sub.seat_limit, sub.active_seats, sub.status, "
        "       sub.renewal_date, sub.annual_cost "
        "FROM software_subscriptions sub "
        "JOIN systems sys ON sub.system_id = sys.system_id "
        "JOIN vendors  v  ON sub.vendor_id = v.vendor_id "
        "WHERE lower(sys.system_name) LIKE lower(?) OR lower(v.vendor_name) LIKE lower(?) "
        "ORDER BY sys.system_name",
        (like, like),
    )
    for sub in rows:
        sub["seats_available"] = sub["seat_limit"] - sub["active_seats"]
        sub["over_limit"] = sub["active_seats"] >= sub["seat_limit"]
    return rows


def list_onboarding_tasks(conn: sqlite3.Connection, employee_id: str) -> list[dict]:
    """One employee's onboarding checklist, earliest due first. The checklist is the system
    of record: a task is done only when this table says so."""
    return _rows(
        conn,
        "SELECT t.task_id, t.task_type, t.description, t.owner_group, t.status, t.due_date, "
        "       t.related_system_id, s.system_name "
        "FROM onboarding_tasks t LEFT JOIN systems s ON t.related_system_id = s.system_id "
        "WHERE t.employee_id = ? ORDER BY t.due_date, t.task_id",
        (employee_id,),
    )


def check_asset_inventory(
    conn: sqlite3.Connection, asset_type: str = "", location: str = ""
) -> list[dict]:
    """Hardware assets, optionally narrowed by type and/or location (substring matches).
    `status` is the operative field: 'available' means it can be assigned now."""
    return _rows(
        conn,
        "SELECT asset_id, asset_type, model, status, location, employee_id, notes "
        "FROM assets WHERE lower(asset_type) LIKE lower(?) AND lower(location) LIKE lower(?) "
        "ORDER BY asset_type, asset_id",
        (f"%{asset_type}%", f"%{location}%"),
    )


def list_employee_tickets(
    conn: sqlite3.Connection, employee_id: str, status: str = ""
) -> list[dict]:
    """An employee's tickets, newest first; optional status filter."""
    return _rows(
        conn,
        "SELECT ticket_id, category, subcategory, priority, status, subject, description, "
        "       created_at, assigned_team, related_system_id "
        "FROM tickets WHERE employee_id = ? AND lower(status) LIKE lower(?) "
        "ORDER BY created_at DESC",
        (employee_id, f"%{status}%"),
    )


# ----------------------------------------------------------------------------- reads (new)


def list_access_requests(
    conn: sqlite3.Connection, employee_id: str, status: str = ""
) -> list[dict]:
    """An employee's access requests with the system name resolved, newest first.

    This is the read that lets a workflow REUSE a blocked request (AR001) instead of
    filing a duplicate. The Lesson 10 server could write access requests but never read them.
    """
    return _rows(
        conn,
        "SELECT ar.request_id, ar.employee_id, ar.system_id, s.system_name, ar.access_level, "
        "       ar.business_justification, ar.status, ar.approver_id, ar.created_at, "
        "       ar.decision_reason "
        "FROM access_requests ar LEFT JOIN systems s ON ar.system_id = s.system_id "
        "WHERE ar.employee_id = ? AND lower(ar.status) LIKE lower(?) "
        "ORDER BY ar.created_at DESC",
        (employee_id, f"%{status}%"),
    )


def get_contract(conn: sqlite3.Connection, query: str) -> list[dict]:
    """Contracts matching an id, a contract name, or a system/vendor name.

    Returns the row plus `document_path`, the corpus file where the clause lives, so the
    agent can cite the contract rather than paraphrase the database.
    """
    like = f"%{query}%"
    return _rows(
        conn,
        "SELECT c.contract_id, c.contract_name, c.document_path, s.system_name, v.vendor_name, "
        "       c.start_date, c.end_date, c.renewal_type, c.renewal_notice_days, c.annual_cost, "
        "       c.owner_department_id, c.status, c.security_review_required "
        "FROM contracts c "
        "JOIN systems s ON c.system_id = s.system_id "
        "JOIN vendors v ON c.vendor_id = v.vendor_id "
        "WHERE c.contract_id = ? OR lower(c.contract_name) LIKE lower(?) "
        "   OR lower(s.system_name) LIKE lower(?) OR lower(v.vendor_name) LIKE lower(?) "
        "ORDER BY c.contract_id",
        (query, like, like, like),
    )


def seat_assignment_status(conn: sqlite3.Connection, employee_id: str, software: str) -> dict:
    """Everything the data records about one person's seat on one system, and what it does not.

    The dataset has no employee-to-seat table: software_subscriptions holds counts only, and
    employees.systems_allowed_by_role is entitlement, not possession. A question like "is
    Noam using a Webex seat?" therefore has no recorded answer. This tool says so explicitly
    and returns the facts that ARE recorded, so the model answers honestly from evidence.
    """
    emp = conn.execute(
        "SELECT employee_id, full_name, systems_allowed_by_role FROM employees WHERE employee_id = ?",
        (employee_id,),
    ).fetchone()
    subs = check_software_subscription(conn, software)
    system_ids = {s["system_id"] for s in subs}
    entitled = None
    if emp is not None:
        allowed = [a.lower() for a in json.loads(emp["systems_allowed_by_role"] or "[]")]
        entitled = any(software.lower() in a for a in allowed)
    return {
        "employee_id": employee_id,
        "employee_found": emp is not None,
        "software": software,
        "seat_assignment_recorded": False,
        "reason": (
            "software_subscriptions records seat counts only; there is no employee-to-seat "
            "table, so whether this person holds a seat is not recorded anywhere."
        ),
        "entitled_by_role": entitled,
        "subscriptions": subs,
        "access_requests": [
            r for r in list_access_requests(conn, employee_id) if r["system_id"] in system_ids
        ],
        "onboarding_tasks": [
            t for t in list_onboarding_tasks(conn, employee_id)
            if t["related_system_id"] in system_ids
        ],
        "tickets": [
            t for t in list_employee_tickets(conn, employee_id)
            if t["related_system_id"] in system_ids
        ],
    }


# ----------------------------------------------------------------------------- writes


def _require_employee(conn: sqlite3.Connection, employee_id: str) -> None:
    if conn.execute("SELECT 1 FROM employees WHERE employee_id = ?", (employee_id,)).fetchone() is None:
        raise ValueError(f"No employee {employee_id!r}. Look them up with get_employee first.")


def create_access_request(
    conn: sqlite3.Connection,
    employee_id: str,
    software: str,
    business_justification: str,
    access_level: str = "standard_user",
) -> dict:
    """File an access request (status pending_approval). Files only; never decides.

    Milestone 4 adds the idempotency key and the approval record this write must answer to.
    """
    _require_employee(conn, employee_id)
    system = conn.execute(
        "SELECT system_id, system_name FROM systems "
        "WHERE lower(system_name) LIKE lower(?) ORDER BY system_name LIMIT 1",
        (f"%{software}%",),
    ).fetchone()
    if system is None:
        raise ValueError(f"No system matching {software!r}.")

    last = conn.execute(
        "SELECT request_id FROM access_requests ORDER BY request_id DESC LIMIT 1"
    ).fetchone()
    next_num = int(last["request_id"][2:]) + 1 if last else 1
    request_id = f"AR{next_num:03d}"
    created_at = config.now_iso()
    conn.execute(
        "INSERT INTO access_requests (request_id, employee_id, system_id, access_level, "
        " business_justification, status, approver_id, created_at, decision_reason) "
        "VALUES (?, ?, ?, ?, ?, 'pending_approval', NULL, ?, NULL)",
        (request_id, employee_id, system["system_id"], access_level, business_justification, created_at),
    )
    conn.commit()
    return {
        "request_id": request_id,
        "employee_id": employee_id,
        "system_id": system["system_id"],
        "system_name": system["system_name"],
        "access_level": access_level,
        "status": "pending_approval",
        "created_at": created_at,
    }


def create_ticket(
    conn: sqlite3.Connection,
    employee_id: str,
    subject: str,
    description: str,
    category: str,
) -> dict:
    """Open a support ticket (status open), routed to a team by category. Opens only; never triages."""
    _require_employee(conn, employee_id)
    assigned_team = TICKET_CATEGORY_TEAMS.get(category.strip().lower(), "IT")
    # TCK-0001... is a separate sequence from the seed's T00N ids, distinguished by prefix.
    last = conn.execute(
        "SELECT ticket_id FROM tickets WHERE ticket_id LIKE 'TCK-%' ORDER BY ticket_id DESC LIMIT 1"
    ).fetchone()
    next_num = int(last["ticket_id"].split("-")[1]) + 1 if last else 1
    ticket_id = f"TCK-{next_num:04d}"
    created_at = config.now_iso()
    conn.execute(
        "INSERT INTO tickets (ticket_id, employee_id, category, subcategory, priority, status, "
        " subject, description, created_at, assigned_team, related_system_id) "
        "VALUES (?, ?, ?, ?, 'medium', 'open', ?, ?, ?, ?, NULL)",
        (ticket_id, employee_id, category, category, subject, description, created_at, assigned_team),
    )
    conn.commit()
    return {
        "ticket_id": ticket_id,
        "employee_id": employee_id,
        "category": category,
        "subcategory": category,
        "priority": "medium",
        "status": "open",
        "subject": subject,
        "description": description,
        "created_at": created_at,
        "assigned_team": assigned_team,
    }
