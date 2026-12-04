"""Scope and loadout policy (agent/policy.py). The spec's Milestone 2 'done when' is here, offline."""

import json
from pathlib import Path

from agent.policy import INTENT_GLOSSARY, LOADOUTS, SCOPE_OF_INTENT, WRITE_TOOLS, Intent, TurnPlan, scope_of, select_tools

CATALOGUE = [
    "list_policies", "get_policy", "search_knowledge_base", "search_hr_documents", "search_documents",
    "get_employee", "check_software_subscription", "list_onboarding_tasks", "check_asset_inventory",
    "list_employee_tickets", "list_access_requests", "get_contract", "check_seat_assignment",
    "create_access_request", "create_ticket",
]
NONE: set[str] = set()


def plan(intent, **kw) -> TurnPlan:
    return TurnPlan(current_intent=intent, requires_tools=kw.pop("requires_tools", True), **kw)


def test_every_intent_has_a_row_a_scope_and_a_glossary_line():
    labels = set(Intent.__args__)
    assert set(LOADOUTS) == labels
    assert set(SCOPE_OF_INTENT) == labels
    for label in labels:
        assert f"  {label} " in INTENT_GLOSSARY, label


def test_no_loadout_row_names_a_write():
    for intent, row in LOADOUTS.items():
        assert not (set(row or []) & WRITE_TOOLS), intent
    for intent in LOADOUTS:
        assert not (set(select_tools(plan(intent, action_confirmed=True), CATALOGUE, NONE)) & WRITE_TOOLS)


def test_visible_tool_set_changes_between_two_questions():
    policy = select_tools(plan("policy_question"), CATALOGUE, NONE)
    ticket = select_tools(plan("ticket_status"), CATALOGUE, NONE)
    assert set(policy) != set(ticket)
    assert "get_policy" in policy and "get_policy" not in ticket
    assert "list_employee_tickets" in ticket and "list_employee_tickets" not in policy
    assert len(policy) < len(CATALOGUE) and len(ticket) < len(CATALOGUE)


def test_scope_follows_intent():
    assert scope_of(plan("onboarding_status")) == "maya"
    assert scope_of(plan("access_request")) == "webex"
    assert scope_of(plan("other")) == "maya"


def test_no_tools_when_nothing_needs_fetching():
    assert select_tools(plan("policy_question", requires_tools=False), CATALOGUE, NONE) == []


def test_other_is_every_read_and_no_write():
    out = select_tools(plan("other"), CATALOGUE, NONE)
    assert set(out) == set(CATALOGUE) - WRITE_TOOLS


def test_also_needs_is_catalogue_validated_and_never_a_write():
    out = select_tools(plan("ticket_status", also_needs=["get_policy", "hallucinated_tool", "create_ticket"]),
                       CATALOGUE, NONE)
    assert "get_policy" in out and "hallucinated_tool" not in out and "create_ticket" not in out


def test_released_write_appears_only_in_webex_scope():
    released = {"create_access_request"}
    assert "create_access_request" in select_tools(plan("access_request"), CATALOGUE, released)
    assert "create_access_request" not in select_tools(plan("onboarding_status"), CATALOGUE, released)
    # released but not in the catalogue → not bound
    assert "create_access_request" not in select_tools(plan("access_request"), CATALOGUE[:-2], released)


def test_golden_turns_can_reach_their_expected_read_tools():
    """SDD policy_check coverage: every golden read expectation is reachable from an accepted intent."""
    golden = json.loads((Path(__file__).resolve().parents[1] / "GOLDEN-DATASETS.json").read_text())
    problems = []
    for session in golden["sessions"]:
        for turn in session["turns"]:
            expected, intents = turn.get("expected_tools"), turn.get("expected_intent")
            if not expected or not intents:
                continue
            for requirement in expected:
                options = {alt.strip() for alt in requirement.split("|")}
                if options & WRITE_TOOLS:
                    continue  # writes are the gate's business, not the table's
                covering = [i for i in intents.split("|")
                            if options & set(select_tools(plan(i.strip()), CATALOGUE, NONE))]
                if not covering:
                    problems.append(f"{session['id']} turn {turn['n']}: {intents} does not arm {requirement}")
    assert problems == [], "\n".join(problems)
