import json

import pytest

from triage_agent.fixtures import Fixtures
from triage_agent.tools import ToolBox


class StubRetriever:
    name = "stub"

    def search(self, query, k):
        return []


def write_fixture(root, sub, key, data):
    folder = root / sub
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{key}.json").write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def make_box(tmp_path):
    """Build a ToolBox over tiny fixtures; `report_error` lets a test plant text in the report."""
    def build(report_error="TimeoutError: waiting for selector #login"):
        write_fixture(tmp_path, "reports", "t-login", {
            "test_id": "t-login", "name": "login works", "component": "auth",
            "error": report_error, "stack": "at login.spec:12", "environment": "staging"})
        runs = [{"run_id": f"r{i}", "status": "fail" if i % 2 else "pass", "duration_s": 3.0,
                 "environment": "staging"} for i in range(6)]
        write_fixture(tmp_path, "histories", "t-login", {"test_id": "t-login", "runs": runs})
        return ToolBox(Fixtures(tmp_path), [], StubRetriever())
    return build


@pytest.fixture
def box(make_box):
    return make_box()


@pytest.fixture(scope="session")
def real():
    """The 24 real cases, their fixtures and a ToolBox over the real docs corpus."""
    from pathlib import Path

    from rag_eval.chunker import load_corpus
    from rag_eval.retrievers import BM25Retriever
    from triage_agent.cases import load_cases

    root = Path(__file__).resolve().parent.parent
    fixtures = Fixtures(root / "data" / "fixtures")
    cases = load_cases(root / "data" / "cases.jsonl", fixtures)
    chunks = load_corpus(root / "docs_corpus")
    return cases, fixtures, ToolBox(fixtures, chunks, BM25Retriever(chunks))
