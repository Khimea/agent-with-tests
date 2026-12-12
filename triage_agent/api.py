"""HTTP service: POST /triage runs the agent on one failed test. No auth, rate limit or deployment config."""
from __future__ import annotations

import asyncio
import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from rag_eval.chunker import load_corpus
from rag_eval.retrievers import BM25Retriever

from triage_agent.agent import run_agent
from triage_agent.fixtures import Fixtures
from triage_agent.tools import ToolBox
from triage_agent.tracing import make_tracer, otlp_exporter_from_env

DEFAULT_MODEL = "claude-haiku-5-5"


class TriageRequest(BaseModel):
    test_id: str


def _default_client():
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise RuntimeError("ANTHROPIC_API_KEY is not set: export it, or pass a client to create_app()")
    from triage_agent.anthropic_client import AnthropicClient
    return AnthropicClient(DEFAULT_MODEL)


def create_app(client=None, data_dir: str | Path = "data", docs_dir: str | Path = "docs_corpus",
               max_steps: int = 8, timeout_s: float = 60.0, tracer=None) -> FastAPI:
    """`client` is a ModelClient or a zero-argument factory; None builds the real Anthropic client on first use.

    Data, client and tracer are all created lazily, so importing this module needs no key, no data directory
    and no exporter.
    """
    app = FastAPI(title="agent-with-tests: failed-test triage")
    state: dict = {}

    def data() -> tuple[Fixtures, ToolBox]:
        if "toolbox" not in state:
            fixtures = Fixtures(Path(data_dir) / "fixtures")
            chunks = load_corpus(docs_dir)
            state["fixtures"], state["toolbox"] = fixtures, ToolBox(fixtures, chunks, BM25Retriever(chunks))
        return state["fixtures"], state["toolbox"]

    def model_client():
        if "client" not in state:
            built = client
            if built is None:
                built = _default_client()
            elif callable(built) and not hasattr(built, "create"):
                built = built()
            state["client"] = built
        return state["client"]

    def active_tracer():
        if "tracer" not in state:
            state["tracer"] = tracer or make_tracer(otlp_exporter_from_env())
        return state["tracer"]

    @app.get("/health")
    async def health() -> dict:
        return {"status": "ok"}

    @app.post("/triage")
    async def triage(request: TriageRequest):
        fixtures, toolbox = data()
        if fixtures.report(request.test_id) is None:
            return JSONResponse({"error": f"Unknown test_id {request.test_id!r}"}, status_code=404)
        try:
            trajectory = await asyncio.wait_for(
                run_agent(model_client(), toolbox, request.test_id, max_steps, active_tracer()), timeout_s)
        except TimeoutError:
            return JSONResponse({"error": f"The agent did not finish within {timeout_s:g}s"}, status_code=504)
        except Exception as exc:  # provider, configuration or network failure
            return JSONResponse({"error": f"{type(exc).__name__}: {exc}", "ended": "error"}, status_code=502)
        if trajectory.ended != "submitted":
            return JSONResponse({"error": f"The agent finished without a verdict ({trajectory.ended}).",
                                 "ended": trajectory.ended}, status_code=502)
        verdict = trajectory.verdict
        return {"test_id": request.test_id, "category": verdict["category"], "evidence": verdict["evidence"],
                "next_step": verdict["next_step"], "steps": trajectory.steps, "ended": trajectory.ended,
                "trace_id": trajectory.trace_id}

    return app


app = create_app()
