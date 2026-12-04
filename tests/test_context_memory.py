"""Context projections and memory safety (agent/context.py, agent/memory.py)."""

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from agent.context import answer_messages, conversation_window, recent_turns, tool_rounds_this_turn, turn_directive
from agent.memory import ConversationMemory, memory_is_safe, needs_distillation
from agent.policy import TurnPlan
from tests.fakes import tool_call


def turn(i, with_tool=False):
    msgs = [HumanMessage(f"q{i}")]
    if with_tool:
        msgs += [tool_call("get_policy", {"policy_id": "P"}, call_id=f"c{i}"), ToolMessage("doc", tool_call_id=f"c{i}", name="get_policy")]
    msgs.append(AIMessage(f"a{i}"))
    return msgs


def test_window_keeps_recent_prose_and_drops_older_tool_traffic():
    messages = turn(1, True) + turn(2, True) + [HumanMessage("q3")]
    window = conversation_window(messages, keep=2)
    assert [m.content for m in window] == ["q2", "a2", "q3"]
    assert recent_turns(messages, 1) == [HumanMessage("q3")]


def test_tool_rounds_count_only_this_turn():
    messages = turn(1, True) + [HumanMessage("q2"), tool_call("a"), ToolMessage("x", tool_call_id="call_1", name="a"), tool_call("b")]
    assert tool_rounds_this_turn(messages) == 2


def test_spent_budget_directive_binds_nothing_and_says_so():
    plan = TurnPlan(current_intent="policy_question", requires_tools=True)
    msgs = answer_messages({"messages": [HumanMessage("q")]}, plan, loadout=[], spent=True)
    assert "tool budget" in msgs[0].content
    assert "Tools available" not in turn_directive([], spent=True)
    assert "Tools available this turn: get_policy" in turn_directive(["get_policy"], spent=False)


def test_memory_is_compared_by_identity_not_count():
    old = {"active_constraints": ["no filing until I say so"]}
    swapped = ConversationMemory(current_intent="x", important_facts=["E001"], active_constraints=["budget 7,500"])
    assert memory_is_safe(old, swapped) is False
    kept = ConversationMemory(current_intent="x", important_facts=["E001"], active_constraints=["no filing until I say so"])
    assert memory_is_safe(old, kept) is True
    withdrawn = ConversationMemory(current_intent="x", decisions=["user lifted: no filing until I say so"])
    assert memory_is_safe(old, withdrawn) is True
    assert memory_is_safe({}, ConversationMemory(current_intent="x")) is False


def test_distillation_triggers_on_message_count():
    assert needs_distillation({"messages": turn(1) * 7}) is True
    assert needs_distillation({"messages": turn(1)}) is False
