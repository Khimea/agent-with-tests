"""The agent's tools: deterministic, local, no network."""
from __future__ import annotations

from typing import Any, Sequence

from triage_agent.fixtures import Fixtures

CATEGORIES = ("product_bug", "flaky_test", "environment", "test_bug", "unknown")
TOOL_NAMES = ("get_failure_report", "get_run_history", "get_recent_changes",
              "search_docs", "submit_triage")

# The argument that identifies a call in evidence sources ("<tool>:<value of this argument>").
PRIMARY_ARG = {"get_failure_report": "test_id", "get_run_history": "test_id",
               "get_recent_changes": "component", "search_docs": "query"}

DEFAULT_HISTORY_RUNS = 5
MAX_HISTORY_RUNS = 20
MAX_SEARCH_CHUNKS = 3
MAX_CHUNK_CHARS = 1500  # keeps tool results bounded; the model sees exactly this text


def tool_schemas() -> list[dict]:
    """Tool definitions in the Anthropic API format."""
    def obj(properties: dict, required: list[str]) -> dict:
        return {"type": "object", "properties": properties, "required": required}

    evidence_item = obj({
        "source": {"type": "string", "description": "tool call the fact came from, as '<tool>:<first argument>'"},
        "field": {"type": "string", "description": "dot path of the field in that tool's output, e.g. 'error' or 'runs.0.status'"},
        "value": {"description": "the exact value seen at that field"},
        "note": {"type": "string", "description": "optional free text"},
    }, ["source", "field", "value"])
    return [
        {"name": "get_failure_report",
         "description": "Return the failure report (error, stack, component, environment) of a failed test.",
         "input_schema": obj({"test_id": {"type": "string"}}, ["test_id"])},
        {"name": "get_run_history",
         "description": "Return the most recent runs (status, duration, environment) of a test, oldest first.",
         "input_schema": obj({"test_id": {"type": "string"},
                              "n": {"type": "integer", "minimum": 1, "maximum": MAX_HISTORY_RUNS,
                                    "description": f"how many recent runs, default {DEFAULT_HISTORY_RUNS}"}},
                             ["test_id"])},
        {"name": "get_recent_changes",
         "description": "Return the recent commits that touched a component.",
         "input_schema": obj({"component": {"type": "string"}}, ["component"])},
        {"name": "search_docs",
         "description": "Search the documentation of the test frameworks and return up to 3 matching sections.",
         "input_schema": obj({"query": {"type": "string"}}, ["query"])},
        {"name": "submit_triage",
         "description": "Submit the final verdict. Ends the run. Evidence must quote values you actually saw in tool results.",
         "input_schema": obj({
             "category": {"type": "string", "enum": list(CATEGORIES)},
             "evidence": {"type": "array", "minItems": 1, "items": evidence_item},
             "next_step": {"type": "string", "description": "one sentence"}},
             ["category", "evidence", "next_step"])},
    ]


def _text(value: Any) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _scalar(value: Any) -> bool:
    return value is None or isinstance(value, (str, int, float, bool))


class ToolBox:
    def __init__(self, fixtures: Fixtures, docs_chunks: Sequence, retriever):
        self.fixtures = fixtures
        self.retriever = retriever
        self._chunk_text = {c.id: c.text for c in docs_chunks}

    # -- validation -----------------------------------------------------------------
    def validate(self, name: str, args: Any) -> str | None:
        """An error message for the model, or None when the call is valid."""
        if name not in TOOL_NAMES:
            return f"Unknown tool: {name!r}. Available tools: {', '.join(TOOL_NAMES)}."
        if not isinstance(args, dict):
            return f"Arguments of {name} must be an object."
        if name in ("get_failure_report", "get_run_history"):
            if not _text(args.get("test_id")):
                return f"{name} requires a non-empty string 'test_id'."
            if name == "get_run_history" and "n" in args:
                n = args["n"]
                if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= MAX_HISTORY_RUNS:
                    return f"'n' must be an integer between 1 and {MAX_HISTORY_RUNS}."
        elif name == "get_recent_changes":
            if not _text(args.get("component")):
                return "get_recent_changes requires a non-empty string 'component'."
        elif name == "search_docs":
            if not _text(args.get("query")):
                return "search_docs requires a non-empty string 'query'."
        else:
            return self._validate_submit(args)
        return None

    @staticmethod
    def _validate_submit(args: dict) -> str | None:
        if args.get("category") not in CATEGORIES:
            return f"'category' must be one of {', '.join(CATEGORIES)}."
        evidence = args.get("evidence")
        if not isinstance(evidence, list) or not evidence:
            return "'evidence' must be a non-empty list."
        for i, item in enumerate(evidence):
            if not isinstance(item, dict):
                return f"evidence[{i}] must be an object."
            if not _text(item.get("source")):
                return f"evidence[{i}] needs a string 'source'."
            if not _text(item.get("field")):
                return f"evidence[{i}] needs a string 'field'."
            if "value" not in item or not _scalar(item["value"]):
                return f"evidence[{i}] needs a scalar 'value'."
            if "note" in item and not isinstance(item["note"], str):
                return f"evidence[{i}].note must be a string."
        if not _text(args.get("next_step")):
            return "'next_step' must be a non-empty string."
        return None

    # -- execution ------------------------------------------------------------------
    def execute(self, name: str, args: dict) -> dict:
        """Run a validated data tool. A missing id returns {"tool_error": ...}; it never raises for that. ("error" is a report field, so it cannot be the marker.)"""
        if name == "get_failure_report":
            return self.fixtures.report(args["test_id"]) or {"tool_error": f"No report for test_id {args['test_id']!r}."}
        if name == "get_run_history":
            history = self.fixtures.history(args["test_id"])
            if history is None:
                return {"tool_error": f"No run history for test_id {args['test_id']!r}."}
            n = args.get("n", DEFAULT_HISTORY_RUNS)
            return {"test_id": history["test_id"], "runs": history["runs"][-n:]}
        if name == "get_recent_changes":
            return self.fixtures.changes(args["component"]) or {"tool_error": f"No changes for component {args['component']!r}."}
        if name == "search_docs":
            hits = self.retriever.search(args["query"], MAX_SEARCH_CHUNKS)
            chunks = [{"id": h.chunk_id, "text": self._chunk_text[h.chunk_id][:MAX_CHUNK_CHARS]}
                      for h in hits if h.chunk_id in self._chunk_text][:MAX_SEARCH_CHUNKS]
            return {"query": args["query"], "chunks": chunks}
        return {"tool_error": f"{name} is not a data tool."}
