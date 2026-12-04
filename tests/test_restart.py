"""State survives a restart: a new runtime on the same checkpoint file resumes the thread."""

from langchain_core.messages import AIMessage

from agent.approvals import NullApprovalStore
from agent.runtime import AgentRuntime
from novaops.schemas import CallerContext
from tests.fakes import FakeStructuredModel, FakeTool, ScriptedModel, tool_call
from tests.test_graph_wiring import Factory, plan
from tests.test_policy import CATALOGUE

CALLER = CallerContext(employee_id="E010", user_group="UG_REGULAR")


def runtime(path, answer, planner):
    return AgentRuntime(checkpoint_path=path, approvals=NullApprovalStore(),
                        tools=[FakeTool(n) for n in CATALOGUE], model_factory=Factory(answer, planner))


async def test_thread_resumes_in_a_new_process(tmp_path):
    path = tmp_path / "ck.sqlite"
    async with runtime(path, ScriptedModel(tool_call("get_policy"), AIMessage("first answer")),
                       FakeStructuredModel(parsed=plan("policy_question"))) as a:
        r1 = await a.run_turn("T", CALLER, "laptop policy?")
    assert r1.status == "completed" and r1.scope == "maya" and r1.tools_called[0]["name"] == "get_policy"
    assert path.exists()

    async with runtime(path, ScriptedModel(AIMessage("you asked about the laptop policy")),
                       FakeStructuredModel(parsed=plan("policy_question", requires_tools=False))) as b:
        restored = await b.get_state("T")
        assert len(restored["messages"]) == 4 and restored["scope"] == "maya"
        r2 = await b.run_turn("T", CALLER, "what did I just ask?")
        after = await b.get_state("T")
    assert r2.loadout == [] and r2.tools_called == []
    assert len(after["messages"]) == 6  # appended, not restarted
    assert "laptop" in r2.answer


async def test_threads_do_not_leak_into_each_other(tmp_path):
    path = tmp_path / "ck.sqlite"
    async with runtime(path, ScriptedModel(AIMessage("a")), FakeStructuredModel(parsed=plan("other", requires_tools=False))) as rt:
        await rt.run_turn("T1", CALLER, "hello")
        assert await rt.get_state("T2") == {}
