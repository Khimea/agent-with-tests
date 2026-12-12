import asyncio

from triage_agent.agent import ScriptedClient, make_turn
from triage_agent.agent_model import AgentModel

VERDICT = {"category": "environment",
           "evidence": [{"source": "get_failure_report:t-login", "field": "error", "value": "x"}],
           "next_step": "Check the runner."}


def generate(model, prompt="t-login"):
    return asyncio.run(model.generate(prompt))


def test_returns_category_as_response_text(box):
    client = ScriptedClient([make_turn([("get_failure_report", {"test_id": "t-login"})], input_tokens=10, output_tokens=2),
                             make_turn([("submit_triage", VERDICT)], input_tokens=30, output_tokens=8)])
    model = AgentModel(client, box)
    response = generate(model)
    assert response.text == "environment"
    assert (response.input_tokens, response.output_tokens) == (40, 10)
    assert model.name == "agent:scripted"


def test_trajectory_is_recorded_by_test_id(box):
    model = AgentModel(ScriptedClient([make_turn([("submit_triage", VERDICT)])]), box)
    generate(model)
    assert set(model.records) == {"t-login"} and model.records["t-login"].ended == "submitted"


def test_run_without_verdict_returns_no_verdict_and_keeps_reason(box):
    model = AgentModel(ScriptedClient([make_turn([], text="no idea", stop_reason="end_turn")]), box)
    response = generate(model)
    assert response.text == "no_verdict"
    assert model.records["t-login"].ended == "no_tool_call"


def test_max_steps_run_returns_no_verdict(box):
    turns = [make_turn([("get_failure_report", {"test_id": "t-login"})]) for _ in range(5)]
    model = AgentModel(ScriptedClient(turns), box, max_steps=2)
    assert generate(model).text == "no_verdict" and model.records["t-login"].ended == "max_steps"


def test_no_verdict_can_never_equal_a_gold_category():
    from triage_agent.tools import CATEGORIES
    assert "no_verdict" not in CATEGORIES
