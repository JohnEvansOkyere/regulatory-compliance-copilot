"""Readable references from placeholder data to the ingested corpus.

Until the obligation register (M5) and change analysis (M7) exist, their tools read fixture
records. Those records name corpus rows with readable references, resolved here to the IDs a sync
of the corpus manifest produces:

- `ref:version:<manifest key>` → the version row ID, e.g. `ref:version:syn-aml@2026`
- `ref:provision:<manifest key>:<path>` → the provision ID,
  e.g. `ref:provision:syn-aml@2026:Part II > s.13`

IDs are computed from the manifest (key, pinned sha256, pipeline version, path), the same way
the sync computes them, so no store access is needed. A test checks every reference resolves to
a row that a sync actually creates.
"""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import JsonValue

from financial_docs_copilot.ports.fixtures import FixtureSource, Record
from financial_docs_copilot.services.ingestion.manifest import Manifest, manifest_key
from financial_docs_copilot.services.ingestion.pipeline import stable_id
from financial_docs_copilot.services.ingestion.sync import version_row_id

PREFIX = "ref:"


class UnknownReference(KeyError):
    """A reference names a manifest entry or form that doesn't exist."""


class ManifestIds:
    """The row and provision IDs a sync of `manifest` produces, computed without syncing."""

    def __init__(self, manifest: Manifest | None) -> None:
        self._sha: dict[str, str] = {}
        if manifest is not None:
            for inst in manifest.instruments:
                for v in inst.versions:
                    if v.sha256 is not None:
                        self._sha[manifest_key(inst.id, v.version_label)] = v.sha256

    def version(self, key: str) -> str:
        if key not in self._sha:
            msg = f"no pinned file for manifest entry {key!r}"
            raise UnknownReference(msg)
        return version_row_id(key, self._sha[key])

    def provision(self, key: str, path: str, occurrence: int = 0) -> str:
        return stable_id("provision", self.version(key), path, occurrence)

    def resolve(self, ref: str) -> str:
        kind, _, rest = ref.removeprefix(PREFIX).partition(":")
        if kind == "version" and rest:
            return self.version(rest)
        if kind == "provision":
            key, _, path = rest.partition(":")
            if key and path:
                return self.provision(key, path)
        msg = f"malformed reference {ref!r}"
        raise UnknownReference(msg)


def resolve_refs(value: JsonValue, ids: ManifestIds) -> JsonValue:
    """`value` with every `ref:` string replaced by the ID it names."""
    if isinstance(value, str):
        return ids.resolve(value) if value.startswith(PREFIX) else value
    if isinstance(value, list):
        return [resolve_refs(v, ids) for v in value]
    if isinstance(value, dict):
        return {k: resolve_refs(v, ids) for k, v in value.items()}
    return value


class ResolvingFixtureSource:
    """A `FixtureSource` whose records have their references resolved."""

    def __init__(self, inner: FixtureSource, ids: ManifestIds) -> None:
        self._inner = inner
        self._ids = ids

    def _resolve(self, records: Sequence[Record]) -> list[Record]:
        return [{k: resolve_refs(v, self._ids) for k, v in r.items()} for r in records]

    def public(self, collection: str) -> Sequence[Record]:
        return self._resolve(self._inner.public(collection))

    def tenant(self, collection: str, tenant_id: str) -> Sequence[Record]:
        return self._resolve(self._inner.tenant(collection, tenant_id))
