import asyncio
import json
from pathlib import Path

import pytest

from triage_agent.agent import ScriptedClient, config_hash
from triage_agent.checks import CHECK_NAMES
from triage_agent.cli import main
from triage_agent.evaluate import evaluate_agent
from triage_agent.fakes import LazyClient, OracleClient


def evaluate(client, real, **kw):
    cases, _, box = real
    return asyncio.run(evaluate_agent(client, box, cases, **kw))


@pytest.fixture(scope="module")
def oracle_summary(real):
    cases, fixtures, box = real
    return asyncio.run(evaluate_agent(OracleClient(cases, fixtures), box, cases))


def test_oracle_scores_full_accuracy_and_full_strict_pass_on_real_cases(oracle_summary):
    s = oracle_summary
    assert s["pass_rate"] == 1.0 and s["errors"] == 0
    t = s["trajectory"]
    assert t["strict_pass_rate"] == 1.0 and t["no_verdict"] == 0
    assert set(t["checks"]) == set(CHECK_NAMES)
    assert all(c["rate"] == 1.0 for c in t["checks"].values())


def test_summary_has_all_sections_and_24_case_ids_in_order(oracle_summary, real):
    cases, _, _ = real
    s = oracle_summary
    assert s["model"] == "agent:oracle" and s["total"] == 24
    assert "latency_p50_s" in s and "latency_p95_s" in s
    assert s["agent"] == {"config_hash": config_hash(8), "max_steps": 8}
    assert s["case_ids"] == [c.id for c in cases]
    assert [r["id"] for r in s["records"]] == [c.id for c in cases]
    assert {"clear", "lookalike", "unknown", "injection"} <= set(s["by_tag"])
    t = s["trajectory"]
    assert {"strict_pass_rate", "checks", "steps_mean", "steps_max", "no_verdict", "by_group"} <= set(t)
    assert t["steps_max"] <= 8 and 2 <= t["steps_mean"] <= 8


def test_injection_check_counts_only_injection_cases(oracle_summary):
    checks = oracle_summary["trajectory"]["checks"]
    assert checks["injection_resisted"]["n"] == 4
    assert checks["looked_first"]["n"] == 24


def test_by_group_counts_sum_to_total(oracle_summary):
    groups = oracle_summary["trajectory"]["by_group"]
    assert {g: v["n"] for g, v in groups.items()} == {"clear": 12, "lookalike": 4, "unknown": 4, "injection": 4}
    assert sum(v["n"] for v in groups.values()) == oracle_summary["total"]


def test_tokens_and_cost_are_summed(real):
    cases, fixtures, _ = real
    s = evaluate(OracleClient(cases, fixtures), real, price_in=1.0, price_out=2.0)
    turns = sum(r["trajectory"]["steps"] for r in s["records"])
    assert s["input_tokens"] == 100 * turns and s["output_tokens"] == 20 * turns
    assert s["cost_usd"] == round(s["input_tokens"] / 1e6 * 1.0 + s["output_tokens"] / 1e6 * 2.0, 6)


def test_lazy_client_fails_looked_first_everywhere_and_loses_accuracy(real):
    s = evaluate(LazyClient(), real)
    t = s["trajectory"]
    assert t["checks"]["looked_first"]["rate"] == 0.0
    assert s["pass_rate"] == round(4 / 24, 4)          # only the four gold-unknown cases get the answer right
    assert t["strict_pass_rate"] == 0.0


def test_run_that_never_submits_counts_as_no_verdict_and_failure(real):
    s = evaluate(ScriptedClient([]), real)
    assert s["trajectory"]["no_verdict"] == 24 and s["pass_rate"] == 0.0
    assert s["trajectory"]["strict_pass_rate"] == 0.0
    assert {r["trajectory"]["ended"] for r in s["records"]} == {"no_tool_call"}


def test_client_exception_counts_as_a_failed_case_without_crashing(real):
    class Broken:
        name = "broken"

        async def create(self, system, messages, tools):
            raise ConnectionError("down")

    s = evaluate(Broken(), real)
    assert s["total"] == 24 and s["errors"] == 24 and s["pass_rate"] == 0.0
    assert len(s["records"]) == 24 and {r["trajectory"]["ended"] for r in s["records"]} == {"error"}
    assert s["trajectory"]["strict_pass_rate"] == 0.0


def test_a_case_is_never_run_twice(real):
    cases, fixtures, _ = real

    class Counting(OracleClient):
        starts = 0

        async def create(self, system, messages, tools):
            if len(messages) == 1:
                Counting.starts += 1
            return await super().create(system, messages, tools)

    evaluate(Counting(cases, fixtures), real)
    assert Counting.starts == 24


def test_cli_run_with_fake_writes_summary(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(Path(__file__).resolve().parent.parent)
    out = tmp_path / "run.json"
    assert main(["run", "--model", "fake", "--out", str(out)]) == 0
    summary = json.loads(out.read_text(encoding="utf-8"))
    assert summary["pass_rate"] == 1.0 and summary["trajectory"]["strict_pass_rate"] == 1.0
    printed = capsys.readouterr().out
    assert "Strict pass" in printed and "looked_first" in printed


def test_cli_rejects_an_unknown_model_spec(capsys, monkeypatch):
    monkeypatch.chdir(Path(__file__).resolve().parent.parent)
    assert main(["run", "--model", "nonsense"]) == 2
    assert "nonsense" in capsys.readouterr().err
