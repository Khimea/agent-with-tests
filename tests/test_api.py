import asyncio
import importlib
import re
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from triage_agent.agent import ScriptedClient
from triage_agent.api import create_app
from triage_agent.fakes import OracleClient

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def oracle_app(real):
    cases, fixtures, _ = real
    return create_app(OracleClient(cases, fixtures), data_dir=ROOT / "data", docs_dir=ROOT / "docs_corpus"), cases


def app_with(client, **kw):
    return TestClient(create_app(client, data_dir=ROOT / "data", docs_dir=ROOT / "docs_corpus", **kw))


def test_triage_returns_verdict_and_trace_id(oracle_app):
    app, cases = oracle_app
    case = cases[0]
    response = TestClient(app).post("/triage", json={"test_id": case.test_id})
    assert response.status_code == 200
    body = response.json()
    assert body["test_id"] == case.test_id and body["category"] == case.gold_category
    assert body["ended"] == "submitted" and body["steps"] >= 2 and body["next_step"]
    assert body["evidence"] and {"source", "field", "value"} <= set(body["evidence"][0])
    assert re.fullmatch(r"[0-9a-f]{32}", body["trace_id"])


def test_two_requests_get_different_trace_ids(oracle_app):
    app, cases = oracle_app
    http = TestClient(app)
    ids = {http.post("/triage", json={"test_id": cases[0].test_id}).json()["trace_id"] for _ in range(2)}
    assert len(ids) == 2


def test_unknown_test_id_is_404(oracle_app):
    app, _ = oracle_app
    http = TestClient(app)
    for bad in ["no-such-test", "../data/cases", ""]:
        response = http.post("/triage", json={"test_id": bad})
        assert response.status_code == 404 and "error" in response.json()


@pytest.mark.parametrize("payload", [{}, {"test_id": 5}, {"other": "x"}])
def test_malformed_body_is_422(oracle_app, payload):
    app, _ = oracle_app
    assert TestClient(app).post("/triage", json=payload).status_code == 422


def test_non_json_body_is_422(oracle_app):
    app, _ = oracle_app
    assert TestClient(app).post("/triage", content="not json", headers={"content-type": "application/json"}).status_code == 422


def test_run_without_verdict_is_502_with_ended(real):
    http = app_with(ScriptedClient([]))
    response = http.post("/triage", json={"test_id": real[0][0].test_id})
    assert response.status_code == 502
    assert response.json()["ended"] == "no_tool_call" and "error" in response.json()


def test_client_exception_is_502(real):
    class Broken:
        name = "broken"

        async def create(self, system, messages, tools):
            raise ConnectionError("provider down")

    response = app_with(Broken()).post("/triage", json={"test_id": real[0][0].test_id})
    assert response.status_code == 502 and "ConnectionError" in response.json()["error"]


def test_slow_client_times_out_504(real):
    class Slow:
        name = "slow"

        async def create(self, system, messages, tools):
            await asyncio.sleep(2)

    response = app_with(Slow(), timeout_s=0.05).post("/triage", json={"test_id": real[0][0].test_id})
    assert response.status_code == 504 and "error" in response.json()


def test_a_client_factory_is_called_lazily_and_once(real):
    cases, fixtures, _ = real
    calls = []

    def factory():
        calls.append(1)
        return OracleClient(cases, fixtures)

    http = TestClient(create_app(factory, data_dir=ROOT / "data", docs_dir=ROOT / "docs_corpus"))
    assert calls == []
    for _ in range(2):
        assert http.post("/triage", json={"test_id": cases[0].test_id}).status_code == 200
    assert calls == [1]


def test_health_ok(oracle_app):
    app, _ = oracle_app
    response = TestClient(app).get("/health")
    assert response.status_code == 200 and response.json() == {"status": "ok"}


def test_import_does_not_require_an_api_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    import triage_agent.api as api
    importlib.reload(api)
    assert isinstance(api.app, FastAPI)


def test_default_app_without_a_key_reports_it_instead_of_calling_out(monkeypatch, real):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    http = TestClient(create_app(data_dir=ROOT / "data", docs_dir=ROOT / "docs_corpus"))
    assert http.get("/health").status_code == 200
    response = http.post("/triage", json={"test_id": real[0][0].test_id})
    assert response.status_code == 502 and "ANTHROPIC_API_KEY" in response.json()["error"]
