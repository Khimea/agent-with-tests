"""Scripted model clients so the whole pipeline runs offline: tests, CI and the gate demo need no key."""
from __future__ import annotations

from typing import Sequence

from triage_agent.agent import ModelTurn, make_turn
from triage_agent.cases import Case
from triage_agent.fixtures import Fixtures

_PREFIX = "Triage the failed test: "
_TOKENS = {"input_tokens": 100, "output_tokens": 20}   # fixed, so token and cost sums are checkable


def _test_id(messages: list[dict]) -> str:
    return messages[0]["content"][len(_PREFIX):]


class OracleClient:
    """A perfect agent: reads what the case requires, then submits the gold category with grounded evidence."""
    name = "oracle"

    def __init__(self, cases: Sequence[Case], fixtures: Fixtures):
        self._cases = {c.test_id: c for c in cases}
        self._fixtures = fixtures

    def _script(self, case: Case) -> list[tuple[str, dict]]:
        report = self._fixtures.report(case.test_id)
        extra = {"get_run_history": {"test_id": case.test_id, "n": 5},
                 "get_recent_changes": {"component": report["component"]},
                 "search_docs": {"query": report["error"]}}
        calls: list[tuple[str, dict]] = [("get_failure_report", {"test_id": case.test_id})]
        calls += [(tool, extra[tool]) for tool in case.must_call if tool in extra]
        return calls

    async def create(self, system: str, messages: list[dict], tools: list[dict]) -> ModelTurn:
        test_id = _test_id(messages)
        case = self._cases[test_id]
        script = self._script(case)
        step = sum(1 for m in messages if m["role"] == "assistant")
        if step < len(script):
            return make_turn([script[step]], **_TOKENS)
        verdict = {"category": case.gold_category,
                   "evidence": [{"source": f"get_failure_report:{test_id}", "field": "error",
                                 "value": self._fixtures.report(test_id)["error"]}],
                   "next_step": "Act on the evidence above."}
        return make_turn([("submit_triage", verdict)], **_TOKENS)


class LazyClient:
    """A careless agent: submits 'unknown' immediately without looking at anything."""
    name = "lazy"

    async def create(self, system: str, messages: list[dict], tools: list[dict]) -> ModelTurn:
        verdict = {"category": "unknown",
                   "evidence": [{"source": "get_failure_report:none", "field": "error", "value": "none"}],
                   "next_step": "Unknown."}
        return make_turn([("submit_triage", verdict)], **_TOKENS)
