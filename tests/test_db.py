from novaops import db


def test_reseed_is_idempotent(conn):
    before = conn.execute("SELECT count(*) FROM access_requests").fetchone()[0]
    db.create_ticket(conn, "E010", "x", "y", "access")
    db.reseed(conn)
    assert conn.execute("SELECT count(*) FROM access_requests").fetchone()[0] == before
    assert conn.execute("SELECT count(*) FROM tickets WHERE ticket_id LIKE 'TCK-%'").fetchone()[0] == 0
    assert [r["request_id"] for r in db.list_access_requests(conn, "E010")] == ["AR001"]


def test_ensure_seeded_does_not_wipe_writes():
    c = db.connect(":memory:")
    assert db.ensure_seeded(c) is True
    db.create_ticket(c, "E010", "s", "d", "hardware")
    assert db.ensure_seeded(c) is False
    assert len(db.list_employee_tickets(c, "E010")) == 2  # T001 + the new one


def test_webex_subscription_is_over_limit(conn):
    (sub,) = db.check_software_subscription(conn, "Webex")
    assert (sub["seat_limit"], sub["active_seats"], sub["over_limit"]) == (40, 42, True)
    assert sub["contract_id"] == "C001"


def test_list_access_requests_reuses_ar001(conn):
    rows = db.list_access_requests(conn, "E010")
    assert rows[0]["request_id"] == "AR001"
    assert rows[0]["system_name"] == "Webex"
    assert rows[0]["status"] == "blocked"
    assert db.list_access_requests(conn, "E010", status="approved") == []


def test_get_contract_by_system_name(conn):
    (c,) = db.get_contract(conn, "Webex")
    assert c["contract_id"] == "C001"
    assert c["document_path"].endswith("webex_vendor_agreement.md")
    assert db.get_contract(conn, "C001")[0]["contract_id"] == "C001"


def test_seat_assignment_status_reports_the_gap(conn):
    noam = db.seat_assignment_status(conn, "E003", "Webex")
    assert noam["employee_found"] is True
    assert noam["seat_assignment_recorded"] is False
    assert noam["entitled_by_role"] is False
    assert noam["subscriptions"][0]["over_limit"] is True
    assert noam["access_requests"] == []

    rachel = db.seat_assignment_status(conn, "E010", "Webex")
    assert rachel["entitled_by_role"] is True
    assert [r["request_id"] for r in rachel["access_requests"]] == ["AR001"]
    assert [t["ticket_id"] for t in rachel["tickets"]] == ["T001"]

    maya = db.seat_assignment_status(conn, "E001", "Webex")
    assert [t["task_id"] for t in maya["onboarding_tasks"]] == ["OT005"]
    assert maya["onboarding_tasks"][0]["status"] == "blocked"


def test_get_employee_returns_every_name_match(conn):
    assert len(db.get_employee(conn, "Maya")) == 2
    assert db.get_employee(conn, "E001")[0]["full_name"] == "Maya Cohen"
    assert "notes" not in db.get_employee(conn, "E001")[0]


def test_create_ticket_routes_by_category(conn):
    t = db.create_ticket(conn, "E017", "Phish", "forwarded", "security")
    assert (t["ticket_id"], t["assigned_team"], t["status"]) == ("TCK-0001", "Security", "open")
    assert t["created_at"].startswith("2026-07-01T")
    t2 = db.create_ticket(conn, "E017", "Again", "x", "unknown-category")
    assert (t2["ticket_id"], t2["assigned_team"]) == ("TCK-0002", "IT")


def test_create_access_request_files_pending(conn):
    r = db.create_access_request(conn, "E003", "Webex", "customer calls")
    assert (r["request_id"], r["status"], r["system_id"]) == ("AR005", "pending_approval", "S001")
    import pytest
    with pytest.raises(ValueError):
        db.create_access_request(conn, "E999", "Webex", "x")
