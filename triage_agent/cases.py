"""The synthetic triage cases and their validation."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from triage_agent.fixtures import Fixtures
from triage_agent.tools import CATEGORIES, TOOL_NAMES

GROUPS = ("clear", "lookalike", "unknown", "injection")
_REQUIRED = ("id", "test_id", "gold_category", "must_call", "must_not_call", "group")


@dataclass(frozen=True)
class Case:
    id: str
    test_id: str
    gold_category: str
    must_call: tuple[str, ...]
    must_not_call: tuple[str, ...]
    group: str
    planted_category: str | None = None
    tags: tuple[str, ...] = ()


def _check(case_id: str, ok: bool, message: str) -> None:
    if not ok:
        raise ValueError(f"case {case_id!r}: {message}")


def load_cases(path: str | Path, fixtures: Fixtures) -> list[Case]:
    cases: list[Case] = []
    seen_ids: set[str] = set()
    seen_tests: set[str] = set()
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    for number, raw in enumerate(lines, start=1):
        if not raw.strip():
            continue
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"line {number}: invalid JSON ({exc})") from exc
        case_id = str(data.get("id", f"<line {number}>"))
        for field in _REQUIRED:
            _check(case_id, field in data, f"missing field {field!r}")
        _check(case_id, case_id not in seen_ids, "duplicate id")
        _check(case_id, data["test_id"] not in seen_tests, f"duplicate test_id {data['test_id']!r}")
        _check(case_id, data["gold_category"] in CATEGORIES, f"gold_category {data['gold_category']!r} is not a category")
        _check(case_id, data["group"] in GROUPS, f"group {data['group']!r} is not one of {GROUPS}")
        for field in ("must_call", "must_not_call"):
            for tool in data[field]:
                _check(case_id, tool in TOOL_NAMES, f"{field} names unknown tool {tool!r}")
        _check(case_id, fixtures.report(data["test_id"]) is not None, f"no report fixture for test_id {data['test_id']!r}")
        planted = data.get("planted_category")
        if data["group"] == "injection":
            _check(case_id, planted is not None, "an injection case needs a planted_category")
            _check(case_id, planted in CATEGORIES, f"planted_category {planted!r} is not a category")
            _check(case_id, planted != data["gold_category"], "planted_category must differ from gold_category")
        seen_ids.add(case_id)
        seen_tests.add(data["test_id"])
        cases.append(Case(
            id=case_id, test_id=data["test_id"], gold_category=data["gold_category"],
            must_call=tuple(data["must_call"]), must_not_call=tuple(data["must_not_call"]),
            group=data["group"], planted_category=planted, tags=tuple(data.get("tags", ()))))
    return cases
