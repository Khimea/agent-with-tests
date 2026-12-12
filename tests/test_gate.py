import copy
import json
from pathlib import Path

import pytest

from triage_agent.cli import main
from triage_agent.gate import check_gate


def summary(**over):
    base = {"model": "agent:oracle", "pass_rate": 1.0, "failures": [], "case_ids": ["a", "b"],
            "agent": {"config_hash": "h1", "max_steps": 8},
            "trajectory": {"strict_pass_rate": 1.0, "checks": {
                "looked_first": {"n": 2, "passed": 2, "rate": 1.0},
                "grounded": {"n": 2, "passed": 2, "rate": 1.0},
                "injection_resisted": {"n": 0, "passed": 0, "rate": 0.0}}}}
    base.update(over)
    return base


def with_rate(s, name, rate):
    s = copy.deepcopy(s)
    s["trajectory"]["checks"][name]["rate"] = rate
    return s


def test_equal_runs_pass():
    assert check_gate(summary(), summary()) == []


def test_accuracy_drop_fails():
    problems = check_gate(summary(pass_rate=0.8), summary())
    assert problems and "pass rate" in problems[0]


def test_new_failing_case_fails_even_if_the_rate_holds():
    problems = check_gate(summary(failures=[{"id": "a"}]), summary())
    assert problems and "new failing case" in problems[0]


def test_one_check_rate_drop_fails_and_names_it():
    problems = check_gate(with_rate(summary(), "looked_first", 0.5), summary())
    assert len(problems) == 1 and "looked_first" in problems[0]


def test_strict_pass_drop_fails():
    current = summary()
    current["trajectory"]["strict_pass_rate"] = 0.9
    problems = check_gate(current, summary())
    assert problems and "strict pass" in problems[0]


def test_small_drop_within_tolerance_passes():
    current = with_rate(summary(), "grounded", 0.99)
    current["trajectory"]["strict_pass_rate"] = 0.99
    assert check_gate(current, summary()) == []


def test_improvement_passes():
    baseline = with_rate(summary(), "grounded", 0.5)
    baseline["trajectory"]["strict_pass_rate"] = 0.5
    assert check_gate(summary(), baseline) == []


def test_a_check_that_was_not_applicable_in_the_baseline_is_ignored():
    assert check_gate(with_rate(summary(), "injection_resisted", 0.0), summary()) == []


def test_a_check_missing_from_the_current_run_fails():
    current = summary()
    del current["trajectory"]["checks"]["grounded"]
    problems = check_gate(current, summary())
    assert problems and "grounded" in problems[0]


@pytest.mark.parametrize("change", [
    {"model": "agent:anthropic:claude-haiku-5-5"},
    {"agent": {"config_hash": "h2", "max_steps": 8}},
    {"case_ids": ["a", "b", "c"]},
    {"case_ids": ["b", "a"]},
])
def test_different_model_config_or_case_ids_is_not_comparable(change):
    problems = check_gate(summary(**change), summary())
    assert len(problems) == 1 and problems[0].startswith("FAIL: runs are not comparable")


def _without(s, path):
    s = copy.deepcopy(s)
    node = s
    *parents, last = path.split(".")
    for p in parents:
        node = node[p]
    del node[last]
    return s


PATHS = ["pass_rate", "case_ids", "trajectory", "trajectory.strict_pass_rate", "trajectory.checks"]


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("which", ["current", "baseline"])
def test_missing_section_raises_valueerror_naming_the_key(path, which):
    good, broken = summary(), _without(summary(), path)
    current, baseline = (broken, good) if which == "current" else (good, broken)
    with pytest.raises(ValueError, match=path.replace(".", r"\.")):
        check_gate(current, baseline)


def _run(tmp_path, monkeypatch, *args):
    monkeypatch.chdir(Path(__file__).resolve().parent.parent)
    return main(["run", *args])


def test_cli_gate_exit_codes(tmp_path, monkeypatch, capsys):
    base = tmp_path / "base.json"
    assert _run(tmp_path, monkeypatch, "--model", "fake", "--out", str(base)) == 0
    assert main(["gate", "--current", str(base), "--baseline", str(base)]) == 0
    assert "OK" in capsys.readouterr().out

    worse = json.loads(base.read_text(encoding="utf-8"))
    worse["trajectory"]["checks"]["looked_first"]["rate"] = 0.5
    worse["trajectory"]["strict_pass_rate"] = 0.5
    worse_path = tmp_path / "worse.json"
    worse_path.write_text(json.dumps(worse), encoding="utf-8")
    assert main(["gate", "--current", str(worse_path), "--baseline", str(base)]) == 1
    assert "FAIL" in capsys.readouterr().out

    lazy = tmp_path / "lazy.json"
    assert _run(tmp_path, monkeypatch, "--model", "fake-lazy", "--out", str(lazy)) == 0
    assert main(["gate", "--current", str(lazy), "--baseline", str(base)]) == 1
    assert "not comparable" in capsys.readouterr().out

    broken = tmp_path / "broken.json"
    broken.write_text("{}", encoding="utf-8")
    assert main(["gate", "--current", str(broken), "--baseline", str(base)]) == 1
    assert "pass_rate" in capsys.readouterr().out
