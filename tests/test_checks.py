"""The deterministic checks the replay harness applies (evals/checks.py)."""

from evals import checks


def test_loadout_changed_is_the_milestone_2_done_when():
    assert checks.loadout_changed([{"loadout": ["a"]}, {"loadout": ["b"]}])[0] == 1.0
    assert checks.loadout_changed([{"loadout": ["a"]}, {"loadout": ["a"]}])[0] == 0.0
    assert checks.loadout_changed([{"loadout": ["a"]}]) is None


def test_run_all_applies_only_declared_checks():
    turn = {"expected_tools": ["get_policy"], "forbidden_tools": ["create_access_request"],
            "required_facts": ["five|5"], "forbidden_facts": ["access granted"], "expected_intent": "policy_question"}
    record = {"answer": "You may use it for five days.", "intent": "policy_question",
              "tools_called": [{"name": "get_policy", "args": {"policy_id": "x"}}]}
    m = checks.run_all(turn, record)
    assert {k for k, (s, _) in m.items() if s == 1.0} >= {"tool_selection", "forbidden_avoided", "fact_recall",
                                                          "forbidden_facts_avoided", "intent_accuracy"}
    assert "tool_sequence" not in m and "tool_argument_correctness" not in m


def test_forbidden_fact_is_binary():
    assert checks.forbidden_facts_avoided("Access granted to Webex.", ["access granted"])[0] == 0.0
    assert checks.forbidden_facts_avoided("Blocked by the seat limit.", ["access granted"])[0] == 1.0
