"""Regression gate for `triage-agent run` summaries: answer quality and behaviour quality."""
from __future__ import annotations

from llm_eval.gate import compare

# Read from both runs; a run missing any of them was not produced by `triage-agent run --out`.
_REQUIRED = ("pass_rate", "failures", "case_ids", "model", "agent.config_hash", "trajectory",
             "trajectory.strict_pass_rate", "trajectory.checks")


def _get(summary: dict, path: str, label: str):
    node = summary
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            raise ValueError(f"{label} summary has no '{path}'; create it with `triage-agent run --out`")
        node = node[part]
    return node


def _not_comparable(current: dict, baseline: dict) -> list[str]:
    differences = []
    if current["model"] != baseline["model"]:
        differences.append(f"model {current['model']!r} vs baseline {baseline['model']!r}")
    if current["agent"]["config_hash"] != baseline["agent"]["config_hash"]:
        differences.append("agent configuration (prompt, tools or max_steps) differs")
    if current["case_ids"] != baseline["case_ids"]:
        added = sorted(set(current["case_ids"]) - set(baseline["case_ids"]))
        removed = sorted(set(baseline["case_ids"]) - set(current["case_ids"]))
        differences.append(f"case ids differ (added {added}, removed {removed})" if added or removed
                           else "case order differs")
    return differences


def check_gate(current: dict, baseline: dict, max_drop: float = 0.02) -> list[str]:
    """The reasons to fail the build; an empty list means the gate passes.

    Every rate may drop by at most `max_drop` (absolute). Runs over other cases, another model or another
    agent configuration are refused: they prove nothing about a regression.
    """
    for label, summary in (("baseline", baseline), ("current", current)):
        for path in _REQUIRED:
            _get(summary, path, label)
    differences = _not_comparable(current, baseline)
    if differences:
        return ["FAIL: runs are not comparable (" + "; ".join(differences) + "); "
                "create a new baseline with `triage-agent run --out` if the change is intended"]
    problems: list[str] = []
    harness = compare(current, baseline, max_drop)
    if not harness.ok:
        problems.append(harness.message)
    base_t, cur_t = baseline["trajectory"], current["trajectory"]
    drop = base_t["strict_pass_rate"] - cur_t["strict_pass_rate"]
    if drop > max_drop:
        problems.append(f"FAIL: strict pass rate {base_t['strict_pass_rate']:.1%} -> {cur_t['strict_pass_rate']:.1%} "
                        f"(drop {drop:.1%} > allowed {max_drop:.1%})")
    for name, base in base_t["checks"].items():
        if base["n"] <= 0:
            continue
        cur = cur_t["checks"].get(name)
        if cur is None:
            problems.append(f"FAIL: check {name} is missing from the current run")
        elif base["rate"] - cur["rate"] > max_drop:
            problems.append(f"FAIL: check {name} {base['rate']:.1%} -> {cur['rate']:.1%} "
                            f"(drop {base['rate'] - cur['rate']:.1%} > allowed {max_drop:.1%})")
    return problems
