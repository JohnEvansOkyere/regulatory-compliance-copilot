"""Placeholder data (obligations, diffs, source updates) points into the ingested corpus by
reference. Every reference must resolve to a row the sync really creates, and obligation
provenance must match that provision exactly (INV-04, INV-05)."""

from __future__ import annotations

import json
import re

import pytest

from financial_docs_copilot.adapters.llm.demo_script import (
    DEMO_MANIFEST_KEY,
    DEMO_PROVISION_PATH,
    demo_script,
)
from financial_docs_copilot.services.fixture_refs import (
    ManifestIds,
    UnknownReference,
    resolve_refs,
)
from unit.agents.support import AS_OF, FIXTURES_ROOT, IDS, corpus_reader, synced_corpus

pytestmark = pytest.mark.anyio

PUBLIC = FIXTURES_ROOT / "public"


def _refs(value: object) -> list[str]:
    if isinstance(value, str):
        return [value] if value.startswith("ref:") else []
    if isinstance(value, list):
        return [r for v in value for r in _refs(v)]
    if isinstance(value, dict):
        return [r for v in value.values() for r in _refs(v)]
    return []


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


async def test_every_placeholder_reference_names_an_ingested_row() -> None:
    store = synced_corpus()
    version_ids = {r.id for r in await store.list_versions()}
    refs = [r for f in sorted(PUBLIC.glob("*.json")) for r in _refs(json.loads(f.read_text()))]
    assert refs, "placeholder data should reference the corpus"
    for ref in refs:
        resolved = IDS.resolve(ref)
        if ref.startswith("ref:version:"):
            assert resolved in version_ids, ref
        else:
            assert await store.get_provision(resolved) is not None, ref


async def test_obligation_provenance_matches_the_ingested_provision() -> None:
    reader = corpus_reader()
    store = synced_corpus()
    obligations = json.loads((PUBLIC / "obligations.json").read_text())
    for raw in obligations:
        o = resolve_refs(raw, IDS)
        assert isinstance(o, dict)
        prov = o["provenance"]
        view = await reader.provision(str(o["provision_id"]), AS_OF)
        assert view is not None, o["obligation_id"]
        record = await store.get_version(view.version_id)
        assert record is not None
        assert (prov["instrument_id"], prov["version_id"], prov["provision_id"]) == (
            view.instrument_id,
            view.version_id,
            view.provision_id,
        )
        assert (prov["provision_path"], prov["page"]) == (view.path, view.page)
        assert (prov["char_start"], prov["char_end"]) == (view.char_start, view.char_end)
        assert prov["parser"] == f"{record.parser_name} {record.parser_version}"
        assert str(o["action"]).split()[0] in view.text  # the duty is stated in that provision


def test_malformed_and_unknown_references_are_refused() -> None:
    for bad in (
        "ref:version:",
        "ref:provision:syn-aml@2026",
        "ref:thing:x",
        "ref:version:no-such@1",
        "ref:provision:syn-circular-old@2019:s.1",  # registered, but has no file
    ):
        with pytest.raises(UnknownReference):
            IDS.resolve(bad)
    assert resolve_refs({"a": ["ref:version:syn-aml@2026", 3, "plain"]}, IDS) == {
        "a": [IDS.version("syn-aml@2026"), 3, "plain"]
    }
    with pytest.raises(UnknownReference):
        ManifestIds(None).version("syn-aml@2026")


async def test_the_demo_script_cites_a_real_provision_with_an_exact_quote() -> None:
    pid = IDS.provision(DEMO_MANIFEST_KEY, DEMO_PROVISION_PATH)
    view = await corpus_reader().provision(pid, AS_OF)
    assert view is not None
    quotes = re.findall(r"'quote': '([^']+)'", str(demo_script(pid)))
    assert quotes and all(q in view.text for q in quotes)
