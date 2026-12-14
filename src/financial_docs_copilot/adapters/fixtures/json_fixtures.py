"""`FixtureSource` backed by JSON files (M1 stub tools only).

Layout under `root`:
    public/<collection>.json              shared regulatory fixtures
    tenants/<tenant_id>/<collection>.json tenant-private fixtures

Tenant isolation is structural: one tenant's directory is the only place `tenant()` reads.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path

from pydantic import JsonValue

_SAFE_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")

Record = Mapping[str, JsonValue]


class JsonFixtureSource:
    def __init__(self, root: Path) -> None:
        self._root = root
        self._cache: dict[Path, tuple[Record, ...]] = {}

    def _load(self, path: Path) -> tuple[Record, ...]:
        if path not in self._cache:
            if not path.exists():
                self._cache[path] = ()
            else:
                data = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
                    msg = f"fixture {path.name} must be a JSON list of objects"
                    raise ValueError(msg)
                self._cache[path] = tuple(data)
        return self._cache[path]

    @staticmethod
    def _check(name: str) -> str:
        # Names come from code, but refuse anything that could escape the fixture root.
        if not _SAFE_NAME.match(name):
            msg = f"invalid fixture name: {name!r}"
            raise ValueError(msg)
        return name

    def public(self, collection: str) -> Sequence[Record]:
        return self._load(self._root / "public" / f"{self._check(collection)}.json")

    def tenant(self, collection: str, tenant_id: str) -> Sequence[Record]:
        return self._load(
            self._root / "tenants" / self._check(tenant_id) / f"{self._check(collection)}.json"
        )
