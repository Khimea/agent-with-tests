import json
from pathlib import Path

import pytest

from triage_agent.fixtures import Fixtures
from triage_agent.tools import CATEGORIES, TOOL_NAMES, ToolBox, tool_schemas

ROOT = Path(__file__).resolve().parent.parent


def _write(root: Path, sub: str, key: str, data: dict) -> None:
    folder = root / sub
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{key}.json").write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def fixtures(tmp_path):
    _write(tmp_path, "reports", "t-login", {
        "test_id": "t-login", "name": "login works", "component": "auth",
        "error": "TimeoutError: waiting for selector #login", "stack": "at login.spec:12",
        "environment": "staging"})
    runs = [{"run_id": f"r{i}", "status": "fail" if i % 2 else "pass",
             "duration_s": 3.5, "environment": "staging"} for i in range(8)]
    _write(tmp_path, "histories", "t-login", {"test_id": "t-login", "runs": runs})
    _write(tmp_path, "changes", "auth", {"component": "auth", "commits": [
        {"sha": "abc1234", "message": "rename login button", "files": ["login.ts"], "age_days": 1}]})
    return Fixtures(tmp_path)


class FakeRetriever:
    name = "fake"

    def __init__(self, ids):
        self.ids = ids

    def search(self, query, k):
        from rag_eval.retrievers import Hit
        return [Hit(i, 1.0) for i in self.ids[:k]]


class FakeChunk:
    def __init__(self, id, text="text"):
        self.id, self.text = id, text


@pytest.fixture
def toolbox(fixtures):
    chunks = [FakeChunk(f"doc#c{i}", f"body {i}") for i in range(6)]
    return ToolBox(fixtures, chunks, FakeRetriever([c.id for c in chunks]))


def _valid_submit(**over):
    args = {"category": "flaky_test",
            "evidence": [{"source": "get_failure_report:t-login", "field": "error", "value": "x"}],
            "next_step": "Re-run and quarantine."}
    args.update(over)
    return args


def test_unknown_tool_is_invalid_and_named(toolbox):
    message = toolbox.validate("rm_rf", {})
    assert message and "rm_rf" in message


def test_missing_test_id_is_invalid(toolbox):
    assert toolbox.validate("get_failure_report", {})
    assert toolbox.validate("get_run_history", {"n": 3})


@pytest.mark.parametrize("n,ok", [(0, False), (21, False), (1, True), (20, True), ("5", False), (True, False)])
def test_run_history_n_bounds(toolbox, n, ok):
    assert (toolbox.validate("get_run_history", {"test_id": "t-login", "n": n}) is None) is ok


def test_wrong_argument_type_is_invalid(toolbox):
    assert toolbox.validate("get_failure_report", {"test_id": 5})
    assert toolbox.validate("search_docs", {"query": ["a"]})
    assert toolbox.validate("get_recent_changes", {"component": None})
    assert toolbox.validate("get_failure_report", "not a dict")


def test_unknown_test_id_returns_error_dict_not_exception(toolbox):
    for name, args in [("get_failure_report", {"test_id": "nope"}),
                       ("get_run_history", {"test_id": "nope"}),
                       ("get_recent_changes", {"component": "nope"})]:
        out = toolbox.execute(name, args)
        assert "tool_error" in out


def test_path_traversal_ids_are_not_found(toolbox):
    for bad in ["../reports/t-login", "..\\reports\\t-login", "/etc/passwd", "a/b", ""]:
        assert "tool_error" in toolbox.execute("get_failure_report", {"test_id": bad})
        assert "tool_error" in toolbox.execute("get_recent_changes", {"component": bad})


def test_failure_report_and_history_and_changes_are_returned(toolbox):
    assert toolbox.execute("get_failure_report", {"test_id": "t-login"})["component"] == "auth"
    history = toolbox.execute("get_run_history", {"test_id": "t-login", "n": 3})
    assert history["test_id"] == "t-login" and [r["run_id"] for r in history["runs"]] == ["r5", "r6", "r7"]
    assert toolbox.execute("get_recent_changes", {"component": "auth"})["commits"][0]["sha"] == "abc1234"


def test_search_docs_returns_at_most_three_chunks_with_ids(toolbox):
    out = toolbox.execute("search_docs", {"query": "anything"})
    assert out["query"] == "anything"
    assert [c["id"] for c in out["chunks"]] == ["doc#c0", "doc#c1", "doc#c2"]
    assert all(set(c) == {"id", "text"} for c in out["chunks"])


def test_submit_triage_accepts_a_valid_verdict(toolbox):
    assert toolbox.validate("submit_triage", _valid_submit()) is None
    assert set(CATEGORIES) == {"product_bug", "flaky_test", "environment", "test_bug", "unknown"}


def test_submit_triage_rejects_unknown_category(toolbox):
    assert toolbox.validate("submit_triage", _valid_submit(category="passed"))


def test_submit_triage_rejects_evidence_without_field(toolbox):
    bad = [{"source": "get_failure_report:t-login", "value": "x"}]
    assert toolbox.validate("submit_triage", _valid_submit(evidence=bad))


@pytest.mark.parametrize("override", [
    {"category": 5}, {"category": None},
    {"evidence": []}, {"evidence": "text"}, {"evidence": None}, {"evidence": ["not an object"]},
    {"next_step": 5}, {"next_step": None},
    {"evidence": [{"source": 1, "field": "error", "value": "x"}]},
    {"evidence": [{"source": "s", "field": 1, "value": "x"}]},
    {"evidence": [{"source": "s", "field": "error"}]},
    {"evidence": [{"field": "error", "value": "x"}]},
    {"evidence": [{"source": "s", "field": "error", "value": "x", "note": 5}]},
])
def test_submit_triage_rejects_each_missing_or_mistyped_required_field(toolbox, override):
    assert toolbox.validate("submit_triage", _valid_submit(**override))


@pytest.mark.parametrize("missing", ["category", "evidence", "next_step"])
def test_submit_triage_rejects_a_missing_top_level_field(toolbox, missing):
    args = _valid_submit()
    del args[missing]
    assert toolbox.validate("submit_triage", args)


def test_submit_triage_ignores_extra_keys(toolbox):
    args = _valid_submit(extra="ignore me")
    args["evidence"][0]["note"] = "free text"
    args["evidence"][0]["unknown"] = 1
    assert toolbox.validate("submit_triage", args) is None


def test_tool_outputs_are_deterministic(toolbox):
    for name, args in [("get_failure_report", {"test_id": "t-login"}),
                       ("get_run_history", {"test_id": "t-login", "n": 4}),
                       ("get_recent_changes", {"component": "auth"}),
                       ("search_docs", {"query": "q"})]:
        assert toolbox.execute(name, args) == toolbox.execute(name, args)


def test_tool_schemas_cover_every_tool_in_anthropic_format():
    schemas = tool_schemas()
    assert [s["name"] for s in schemas] == list(TOOL_NAMES)
    for s in schemas:
        assert s["description"] and s["input_schema"]["type"] == "object"


def test_fixtures_lists_test_ids_sorted(fixtures):
    assert fixtures.test_ids() == ["t-login"]
    assert fixtures.report("missing") is None


def test_toolbox_from_the_real_docs_corpus_retrieves_a_known_chunk(fixtures):
    from rag_eval.chunker import load_corpus
    from rag_eval.retrievers import BM25Retriever

    chunks = load_corpus(ROOT / "docs_corpus")
    assert len({c.doc for c in chunks}) == 6
    box = ToolBox(fixtures, chunks, BM25Retriever(chunks))
    out = box.execute("search_docs", {"query": "DEVICE"})
    assert out["chunks"][0]["id"] == "Framework-Playwright#pruebas-mobile-y-responsive"
    assert len(out["chunks"]) <= 3


def test_not_found_marker_does_not_collide_with_the_report_error_field(toolbox):
    report = toolbox.execute("get_failure_report", {"test_id": "t-login"})
    assert report["error"].startswith("TimeoutError") and "tool_error" not in report
    missing = toolbox.execute("get_failure_report", {"test_id": "nope"})
    assert "tool_error" in missing and "error" not in missing
