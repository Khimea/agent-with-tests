import asyncio
import json
import re
import sys
from pathlib import Path

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from triage_agent.agent import ScriptedClient, make_turn, run_agent
from triage_agent.cli import main
from triage_agent.evaluate import evaluate_agent
from triage_agent.fakes import OracleClient
from triage_agent.tracing import make_tracer, otlp_exporter_from_env

VERDICT = {"category": "flaky_test",
           "evidence": [{"source": "get_failure_report:t-login", "field": "error", "value": "x"}],
           "next_step": "Re-run it."}


@pytest.fixture
def traced():
    exporter = InMemorySpanExporter()
    return exporter, make_tracer(exporter)


def run(client, box, tracer, max_steps=8):
    return asyncio.run(run_agent(client, box, "t-login", max_steps=max_steps, tracer=tracer))


def spans_in_order(exporter):
    """The root first, then its children in the order they finished. Start times can tie on a coarse clock
    (Windows), but children of one run finish strictly one after another."""
    finished = list(exporter.get_finished_spans())
    return [s for s in finished if s.parent is None] + [s for s in finished if s.parent is not None]


def test_span_tree_matches_the_trajectory_order(box, traced):
    exporter, tracer = traced
    client = ScriptedClient([make_turn([("get_failure_report", {"test_id": "t-login"})]),
                             make_turn([("get_run_history", {"test_id": "t-login", "n": 2})]),
                             make_turn([("submit_triage", VERDICT)])])
    run(client, box, tracer)
    spans = spans_in_order(exporter)
    assert [s.name for s in spans] == ["triage", "llm_call", "tool:get_failure_report", "llm_call",
                                       "tool:get_run_history", "llm_call", "tool:submit_triage"]
    root = spans[0]
    assert all(s.parent.span_id == root.context.span_id for s in spans[1:])
    assert len({s.context.trace_id for s in spans}) == 1
    assert [s.attributes["step"] for s in spans[1:]] == [1, 1, 2, 2, 3, 3]


def test_root_span_carries_test_id_ended_steps_and_tokens(box, traced):
    exporter, tracer = traced
    client = ScriptedClient([make_turn([("get_failure_report", {"test_id": "t-login"})], input_tokens=10, output_tokens=2),
                             make_turn([("submit_triage", VERDICT)], input_tokens=30, output_tokens=8)])
    run(client, box, tracer)
    root = spans_in_order(exporter)[0]
    assert dict(root.attributes) == {"test_id": "t-login", "ended": "submitted", "steps": 2,
                                     "input_tokens": 40, "output_tokens": 10}
    llm = [s for s in spans_in_order(exporter) if s.name == "llm_call"]
    assert llm[0].attributes["stop_reason"] == "tool_use" and llm[1].attributes["input_tokens"] == 30


def test_tool_span_records_arguments_and_ok_outcome(box, traced):
    exporter, tracer = traced
    run(ScriptedClient([make_turn([("get_run_history", {"test_id": "t-login", "n": 2})]),
                        make_turn([("submit_triage", VERDICT)])]), box, tracer)
    span = next(s for s in exporter.get_finished_spans() if s.name == "tool:get_run_history")
    assert json.loads(span.attributes["args"]) == {"test_id": "t-login", "n": 2}
    assert span.attributes["outcome"] == "ok"


def test_invalid_call_span_has_outcome_invalid(box, traced):
    exporter, tracer = traced
    run(ScriptedClient([make_turn([("rm_rf", {"path": "/"})]), make_turn([("submit_triage", VERDICT)])]), box, tracer)
    span = next(s for s in exporter.get_finished_spans() if s.name == "tool:rm_rf")
    assert span.attributes["outcome"] == "invalid"


def test_tool_error_span_has_outcome_error(box, traced):
    exporter, tracer = traced
    run(ScriptedClient([make_turn([("get_failure_report", {"test_id": "nope"})]),
                        make_turn([("submit_triage", VERDICT)])]), box, tracer)
    span = next(s for s in exporter.get_finished_spans() if s.name == "tool:get_failure_report")
    assert span.attributes["outcome"] == "error"


def test_trace_ids_exist_without_any_exporter(box):
    tracer = make_tracer()
    first = run(ScriptedClient([make_turn([("submit_triage", VERDICT)])]), box, tracer)
    second = run(ScriptedClient([make_turn([("submit_triage", VERDICT)])]), box, tracer)
    assert re.fullmatch(r"[0-9a-f]{32}", first.trace_id) and first.trace_id != second.trace_id


def test_no_tracer_means_no_trace_id(box):
    t = run(ScriptedClient([make_turn([("submit_triage", VERDICT)])]), box, None)
    assert t.trace_id is None and t.ended == "submitted"


def test_make_tracer_does_not_install_a_global_provider():
    make_tracer(InMemorySpanExporter())
    assert not isinstance(trace.get_tracer_provider(), TracerProvider)


def test_otlp_exporter_is_none_when_env_unset(monkeypatch):
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    assert otlp_exporter_from_env() is None


def test_missing_otlp_package_raises_a_clear_error(monkeypatch):
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:6006")
    monkeypatch.setitem(sys.modules, "opentelemetry.exporter.otlp.proto.http.trace_exporter", None)
    with pytest.raises(RuntimeError, match=r"\.\[phoenix\]"):
        otlp_exporter_from_env()


def test_evaluate_agent_emits_one_root_span_per_case(real):
    cases, fixtures, box = real
    exporter = InMemorySpanExporter()
    summary = asyncio.run(evaluate_agent(OracleClient(cases, fixtures), box, cases, tracer=make_tracer(exporter)))
    roots = [s for s in exporter.get_finished_spans() if s.name == "triage"]
    assert len(roots) == 24 == summary["total"]
    assert {s.attributes["test_id"] for s in roots} == {c.test_id for c in cases}


def test_cli_trace_flag_needs_an_endpoint(monkeypatch, capsys):
    monkeypatch.chdir(Path(__file__).resolve().parent.parent)
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    assert main(["run", "--model", "fake", "--trace"]) == 2
    assert "OTEL_EXPORTER_OTLP_ENDPOINT" in capsys.readouterr().err
