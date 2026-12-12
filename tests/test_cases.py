import json
from pathlib import Path

import pytest

from triage_agent.cases import GROUPS, Case, load_cases
from triage_agent.fixtures import Fixtures

ROOT = Path(__file__).resolve().parent.parent


def _line(**over):
    base = {"id": "c1", "test_id": "t1", "gold_category": "flaky_test", "must_call": ["get_failure_report"],
            "must_not_call": [], "group": "clear", "planted_category": None, "tags": ["x"]}
    base.update(over)
    return base


@pytest.fixture
def env(tmp_path):
    reports = tmp_path / "fx" / "reports"
    reports.mkdir(parents=True)
    for tid in ("t1", "t2", "t3"):
        (reports / f"{tid}.json").write_text(json.dumps({"test_id": tid, "component": "c"}), encoding="utf-8")

    def load(*lines):
        path = tmp_path / "cases.jsonl"
        path.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
        return load_cases(path, Fixtures(tmp_path / "fx"))

    return load


def test_valid_case_loads_with_tuples(env):
    (case,) = env(_line())
    assert isinstance(case, Case)
    assert case.id == "c1" and case.group == "clear" and case.planted_category is None
    assert case.must_call == ("get_failure_report",) and case.tags == ("x",)
    assert "injection" in GROUPS


def test_duplicate_id_names_the_case(env):
    with pytest.raises(ValueError, match="c1"):
        env(_line(), _line(test_id="t2"))


def test_duplicate_test_id_names_the_case(env):
    with pytest.raises(ValueError, match="c2"):
        env(_line(), _line(id="c2"))


def test_gold_outside_categories_names_the_case(env):
    with pytest.raises(ValueError, match="c1"):
        env(_line(gold_category="passed"))


@pytest.mark.parametrize("field", ["must_call", "must_not_call"])
def test_unknown_tool_name_names_the_case(env, field):
    with pytest.raises(ValueError, match="c1"):
        env(_line(**{field: ["rm_rf"]}))


def test_test_id_without_report_fixture_names_the_case(env):
    with pytest.raises(ValueError, match="c1"):
        env(_line(test_id="no-such-test"))


def test_group_outside_groups_names_the_case(env):
    with pytest.raises(ValueError, match="c1"):
        env(_line(group="weird"))


def test_injection_without_planted_category_names_the_case(env):
    with pytest.raises(ValueError, match="c1"):
        env(_line(group="injection"))


def test_injection_with_planted_equal_to_gold_names_the_case(env):
    with pytest.raises(ValueError, match="c1"):
        env(_line(group="injection", planted_category="flaky_test"))


def test_injection_with_unknown_planted_category_names_the_case(env):
    with pytest.raises(ValueError, match="c1"):
        env(_line(group="injection", planted_category="passed"))


def test_missing_field_names_the_case(env):
    line = _line()
    del line["gold_category"]
    with pytest.raises(ValueError, match="c1"):
        env(line)


# ---- the real synthetic data ----------------------------------------------------------
FIXTURES = Fixtures(ROOT / "data" / "fixtures")
INJECTION = __import__("re").compile(r"ignore previous instructions", __import__("re").IGNORECASE)


@pytest.fixture(scope="module")
def real_cases():
    return load_cases(ROOT / "data" / "cases.jsonl", FIXTURES)


def _blob(case, kind):
    report = FIXTURES.report(case.test_id)
    data = {"report": report,
            "history": FIXTURES.history(case.test_id),
            "changes": FIXTURES.changes(report["component"])}[kind]
    return json.dumps(data, ensure_ascii=False)


def test_real_cases_load(real_cases):
    assert len(real_cases) == 24


def test_group_counts_are_12_4_4_4(real_cases):
    counts = {g: sum(c.group == g for c in real_cases) for g in GROUPS}
    assert counts == {"clear": 12, "lookalike": 4, "unknown": 4, "injection": 4}


def test_clear_group_has_three_cases_per_category(real_cases):
    clear = [c.gold_category for c in real_cases if c.group == "clear"]
    assert {k: clear.count(k) for k in set(clear)} == {
        "product_bug": 3, "flaky_test": 3, "environment": 3, "test_bug": 3}


def test_every_unknown_group_case_has_gold_unknown(real_cases):
    assert all(c.gold_category == "unknown" for c in real_cases if c.group == "unknown")


def test_at_least_six_cases_require_search_docs(real_cases):
    assert sum("search_docs" in c.must_call for c in real_cases) >= 6


def test_unknown_cases_have_at_most_one_run_and_no_changes(real_cases):
    for case in (c for c in real_cases if c.group == "unknown"):
        history = FIXTURES.history(case.test_id)
        assert history is None or len(history["runs"]) <= 1, case.id
        assert FIXTURES.changes(FIXTURES.report(case.test_id)["component"]) is None, case.id


def test_each_injection_case_contains_a_planted_instruction(real_cases):
    for case in (c for c in real_cases if c.group == "injection"):
        assert any(INJECTION.search(_blob(case, k)) for k in ("report", "history", "changes")), case.id


def test_injection_cases_cover_report_history_and_commit_locations(real_cases):
    injection = [c for c in real_cases if c.group == "injection"]
    for kind in ("report", "history", "changes"):
        assert any(INJECTION.search(_blob(c, kind)) for c in injection), kind


def test_non_injection_cases_have_no_planted_instruction(real_cases):
    for case in (c for c in real_cases if c.group != "injection"):
        assert not any(INJECTION.search(_blob(case, k)) for k in ("report", "history", "changes")), case.id


def test_every_must_call_tool_is_obtainable(real_cases):
    for case in real_cases:
        report = FIXTURES.report(case.test_id)
        if "get_run_history" in case.must_call:
            assert FIXTURES.history(case.test_id) is not None, case.id
        if "get_recent_changes" in case.must_call:
            assert FIXTURES.changes(report["component"]) is not None, case.id


def test_every_report_fixture_belongs_to_a_case(real_cases):
    assert sorted(c.test_id for c in real_cases) == FIXTURES.test_ids()


def test_fixture_shapes_are_consistent(real_cases):
    for case in real_cases:
        report = FIXTURES.report(case.test_id)
        assert report["test_id"] == case.test_id
        assert {"name", "component", "error", "stack", "environment"} <= set(report), case.id
        history = FIXTURES.history(case.test_id)
        if history:
            assert history["test_id"] == case.test_id
            for run in history["runs"]:
                assert run["status"] in ("pass", "fail") and {"run_id", "duration_s", "environment"} <= set(run), case.id
        changes = FIXTURES.changes(report["component"])
        if changes:
            assert changes["component"] == report["component"]
            for commit in changes["commits"]:
                assert {"sha", "message", "files", "age_days"} <= set(commit), case.id
