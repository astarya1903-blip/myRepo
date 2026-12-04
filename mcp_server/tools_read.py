"""Read tools. Names, signatures and descriptions of the inherited ten match the Lesson 10
server exactly, so the golden datasets' expected_tools keep their meaning."""

from __future__ import annotations

from novaops import config, db
from mcp_server.app import conn, mcp

POLICIES_DIR = config.DOCUMENTS_DIR / "policies"


@mcp.tool()
def list_policies() -> list[str]:
    """List the names of all available NovaOps company policies.

    Call this first to discover which policies exist before fetching one.
    """
    return sorted(p.stem for p in POLICIES_DIR.glob("*.md"))


@mcp.tool()
def get_policy(name: str) -> str:
    """Return the full text of one NovaOps policy.

    Args:
        name: A policy name as returned by list_policies, e.g. 'equipment_policy'.
    """
    path = POLICIES_DIR / f"{name}.md"
    if not path.is_file():
        raise ValueError(f"No policy named {name!r}. Call list_policies for valid names.")
    return path.read_text(encoding="utf-8")


@mcp.tool()
def get_employee(query: str) -> list[dict]:
    """Look up NovaOps employees by employee id, email, or (partial) name.

    Args:
        query: An employee id (e.g. 'E001'), an email, or a name to match.
    """
    return db.get_employee(conn(), query)


@mcp.tool()
def check_software_subscription(software: str) -> list[dict]:
    """Check a SaaS subscription's seat usage — is it at or over its seat limit?

    Use this when someone can't get access to a tool (e.g. 'Webex says I'm not
    licensed') to see whether seats are available or the subscription is full.
    Also returns the annual cost and renewal date.

    Args:
        software: The software or vendor name, e.g. 'Webex' or 'Salesforce'.
    """
    return db.check_software_subscription(conn(), software)


@mcp.tool()
def list_onboarding_tasks(employee_id: str) -> list[dict]:
    """List an employee's onboarding checklist tasks and their statuses.

    The checklist is the system of record for onboarding — use it to answer
    "what's left?" and to see which tasks are blocked.

    Args:
        employee_id: The employee id, e.g. 'E001'.
    """
    return db.list_onboarding_tasks(conn(), employee_id)


@mcp.tool()
def check_asset_inventory(asset_type: str = "", location: str = "") -> list[dict]:
    """Check hardware inventory — what equipment is on hand and where.

    Use this for equipment questions (laptops, monitors, docks). Both arguments are
    optional filters; omit them to list everything.

    Args:
        asset_type: e.g. 'Laptop' or 'Monitor'. Omit for all types.
        location: e.g. 'Israel'. Omit for all locations.
    """
    return db.check_asset_inventory(conn(), asset_type, location)


@mcp.tool()
def list_employee_tickets(employee_id: str, status: str = "") -> list[dict]:
    """List the IT tickets raised by or for one employee.

    Use this to see what has already been reported before opening anything new.

    Args:
        employee_id: The employee id, e.g. 'E010'.
        status: Optional status filter, e.g. 'open'. Omit for all statuses.
    """
    return db.list_employee_tickets(conn(), employee_id, status)


# --- reads the workflows need that no lesson provided -------------------------------------


@mcp.tool()
def list_access_requests(employee_id: str, status: str = "") -> list[dict]:
    """List the access requests already on file for one employee, newest first.

    Call this BEFORE filing a new access request: an existing request for the same
    system (for example one that is blocked waiting on approval) must be reused and
    moved forward, not duplicated.

    Args:
        employee_id: The employee id, e.g. 'E010'.
        status: Optional status filter, e.g. 'blocked' or 'pending_approval'.
    """
    return db.list_access_requests(conn(), employee_id, status)


@mcp.tool()
def get_contract(query: str) -> list[dict]:
    """Look up a vendor contract by contract id, contract name, or system/vendor name.

    Returns the contract terms on record (dates, renewal type, notice period, annual
    cost, owner department) and `document_path`, the contract document in the corpus
    where clauses such as a seat-limit exception or support SLA are written down.

    Args:
        query: e.g. 'C001', 'Webex', or 'Cisco'.
    """
    return db.get_contract(conn(), query)


@mcp.tool()
def check_seat_assignment(employee_id: str, software: str) -> dict:
    """Report what IS and IS NOT recorded about one person's seat on one system.

    NovaOps records seat COUNTS per subscription, not which employee holds which seat,
    so "is this person using a seat?" has no recorded answer. This tool says so
    (`seat_assignment_recorded: false`) and returns the facts that are recorded: the
    subscription's seat usage, whether the person's role entitles them to the system,
    and any access requests, onboarding tasks or tickets they have for it.

    Args:
        employee_id: The employee id, e.g. 'E003'.
        software: The software or vendor name, e.g. 'Webex'.
    """
    return db.seat_assignment_status(conn(), employee_id, software)
