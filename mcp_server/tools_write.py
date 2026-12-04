"""Write tools. They file; they never decide. In Milestone 4 each gains an idempotency key
and the access request is released only against a recorded approval."""

from __future__ import annotations

from novaops import db
from mcp_server.app import conn, mcp


@mcp.tool()
def create_access_request(employee_id: str, software: str, business_justification: str) -> dict:
    """File an access request for an employee to a system (status: pending_approval).

    This WRITES to the database. Use it only after confirming who the employee is
    and that access is warranted. The request is created pending a human approval
    decision — it does not grant access on its own.

    Args:
        employee_id: The employee id the access is for, e.g. 'E001'.
        software: The software or system to request, e.g. 'Webex'.
        business_justification: A short reason for the request.
    """
    return db.create_access_request(conn(), employee_id, software, business_justification)


@mcp.tool()
def create_ticket(employee_id: str, subject: str, description: str, category: str) -> dict:
    """File a new IT support ticket for an employee (status: open).

    This WRITES to the database. The ticket is routed to a team by category; it does
    not triage, prioritize, or resolve anything. Check list_employee_tickets first so
    an issue already reported is not filed twice.

    Args:
        employee_id: The employee id, e.g. 'E010'.
        subject: One-line summary.
        description: What is wrong, and what was already tried.
        category: 'Access', 'Hardware', 'Network', 'Security' or 'Onboarding'.
    """
    return db.create_ticket(conn(), employee_id, subject, description, category)
