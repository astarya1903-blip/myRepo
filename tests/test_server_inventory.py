"""The tool inventory is a contract: the ten Lesson 10 names stay exact, and the gaps are closed."""

import asyncio
from pathlib import Path

import pytest

from mcp_server import app, server
from novaops import db
from retrieval.ingest import build_indexes
from retrieval.search import Retriever
from tests.fakes import FakeEmbedder

FIXTURES = Path(__file__).parent / "fixtures" / "documents"

INHERITED = {
    "list_policies", "get_policy", "search_knowledge_base", "search_hr_documents",
    "get_employee", "check_software_subscription", "list_onboarding_tasks",
    "check_asset_inventory", "list_employee_tickets", "create_access_request",
}
LESSON_8 = {"create_ticket"}
GAPS = {"list_access_requests", "get_contract", "check_seat_assignment", "search_documents"}


def test_inventory_is_exactly_the_contract():
    assert set(server.tool_names()) == INHERITED | LESSON_8 | GAPS
    assert len(server.tool_names()) == 15


@pytest.fixture
def served(tmp_path):
    embed = FakeEmbedder()
    build_indexes(FIXTURES, tmp_path, embed)
    c = db.connect(":memory:")
    db.reseed(c)
    app.reset_state(c, Retriever(embed, tmp_path))
    yield
    app.reset_state(None, None)


def call(name: str, **args):
    tool = app.mcp._tool_manager.get_tool(name)
    return asyncio.run(tool.run(args))


def test_search_documents_filters_by_caller(served):
    q = "manager one-on-one meeting with each report"
    as_e018 = call("search_documents", query=q, caller_employee_id="E018")  # UG_REGULAR, manages people
    assert as_e018[0]["source"] == "documents/manager_playbook/1-1s.md"
    as_e001 = call("search_documents", query=q, caller_employee_id="E001")
    assert as_e001 and all(h["audience"] == "all" for h in as_e001)
    assert call("search_documents", query=q, caller_employee_id="E001", collections="manager_playbook") == []


def test_inherited_search_tools_stay_in_lane(served):
    kb = call("search_knowledge_base", query="Webex not licensed")
    assert kb and all(h["collection"] == "it_kb" for h in kb)
    assert {"source", "section", "text", "score"} <= set(kb[0])
    hr = call("search_hr_documents", query="remote equipment budget")
    assert hr and all(h["collection"] in {"employment", "internal_memos"} for h in hr)


def test_gap_tools_over_mcp(served):
    assert call("list_access_requests", employee_id="E010")[0]["request_id"] == "AR001"
    assert call("get_contract", query="Webex")[0]["contract_id"] == "C001"
    gap = call("check_seat_assignment", employee_id="E003", software="Webex")
    assert gap["seat_assignment_recorded"] is False and gap["entitled_by_role"] is False
    assert call("list_policies") and "equipment_policy" in call("list_policies")
