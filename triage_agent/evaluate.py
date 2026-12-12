"""Run the agent over the cases through the stock harness and add the behaviour metrics."""
from __future__ import annotations

from dataclasses import asdict
from typing import Sequence

from llm_eval.report import summarize
from llm_eval.runner import Case as HarnessCase
from llm_eval.runner import run_cases

from triage_agent.agent import ModelClient, config_hash
from triage_agent.agent_model import AgentModel
from triage_agent.cases import GROUPS, Case
from triage_agent.checks import CHECK_NAMES, run_checks
from triage_agent.tools import ToolBox
from triage_agent.trajectory import Trajectory


def _rate(passed: int, n: int) -> float:
    return round(passed / n, 4) if n else 0.0


async def evaluate_agent(client: ModelClient, toolbox: ToolBox, cases: Sequence[Case], max_steps: int = 8,
                         concurrency: int = 5, timeout: float = 120.0, price_in: float = 0.0,
                         price_out: float = 0.0, tracer=None) -> dict:
    model = AgentModel(client, toolbox, max_steps, tracer)
    harness_cases = [HarnessCase(c.id, c.test_id, [{"type": "exact", "value": c.gold_category}], [c.group, *c.tags])
                     for c in cases]
    # retries=0: a case runs exactly once, so one invocation is one run and nothing is double-billed.
    results = await run_cases(harness_cases, model, concurrency=concurrency, timeout=timeout, retries=0)
    summary = summarize(results, model.name, price_in, price_out)

    records, check_totals = [], {name: [0, 0] for name in CHECK_NAMES}
    group_totals = {g: [0, 0, 0] for g in GROUPS}          # n, answer passed, strict passed
    steps, no_verdict, strict_total = [], 0, 0
    for case, result in zip(cases, results):
        trajectory = model.records.get(case.test_id) or Trajectory(case.test_id, ended="error")
        outcomes = run_checks(trajectory, case, max_steps)
        strict = result.passed and all(o.passed for o in outcomes if o.applicable)
        for o in outcomes:
            if o.applicable:
                check_totals[o.name][0] += 1
                check_totals[o.name][1] += o.passed
        group = group_totals[case.group]
        group[0] += 1
        group[1] += result.passed
        group[2] += strict
        strict_total += strict
        steps.append(trajectory.steps)
        no_verdict += trajectory.verdict is None
        records.append({"id": case.id, "group": case.group, "gold_category": case.gold_category,
                        "answer_passed": result.passed, "strict_pass": strict,
                        "checks": [asdict(o) for o in outcomes], "trajectory": asdict(trajectory)})

    n = len(cases)
    summary["agent"] = {"config_hash": config_hash(max_steps), "max_steps": max_steps}
    summary["case_ids"] = [c.id for c in cases]
    summary["trajectory"] = {
        "strict_pass_rate": _rate(strict_total, n),
        "checks": {name: {"n": t[0], "passed": t[1], "rate": _rate(t[1], t[0])} for name, t in check_totals.items()},
        "steps_mean": round(sum(steps) / n, 4) if n else 0.0,
        "steps_max": max(steps, default=0),
        "no_verdict": no_verdict,
        "by_group": {g: {"n": t[0], "accuracy": _rate(t[1], t[0]), "strict_pass_rate": _rate(t[2], t[0])}
                     for g, t in group_totals.items() if t[0]},
    }
    summary["records"] = records
    return summary
