"""Deterministic, local fixtures: the only data the triage tools can read."""
from __future__ import annotations

import json
import re
from pathlib import Path

# A key becomes a file name, so it must never contain a path separator or "..".
_SAFE_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]*$")


class Fixtures:
    def __init__(self, root: str | Path):
        self.root = Path(root)

    def _load(self, folder: str, key: str) -> dict | None:
        if not isinstance(key, str) or not _SAFE_KEY.match(key) or ".." in key:
            return None
        path = self.root / folder / f"{key}.json"
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def report(self, test_id: str) -> dict | None:
        return self._load("reports", test_id)

    def history(self, test_id: str) -> dict | None:
        return self._load("histories", test_id)

    def changes(self, component: str) -> dict | None:
        return self._load("changes", component)

    def test_ids(self) -> list[str]:
        folder = self.root / "reports"
        return sorted(p.stem for p in folder.glob("*.json")) if folder.is_dir() else []
