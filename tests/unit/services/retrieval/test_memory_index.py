"""In-memory index: scope applied before top-k (INV-13, M3 pitfall), tenant visibility,
excluded provisions, and deterministic hash embeddings (INV-16)."""

from __future__ import annotations

import math

import pytest

from financial_docs_copilot.adapters.retrieval.hash_embeddings import HashEmbeddings
from financial_docs_copilot.adapters.retrieval.memory_index import InMemoryRetrievalIndex
from financial_docs_copilot.domain.retrieval import RetrievalUnit, UnitStrategy, Visibility
from financial_docs_copilot.ports.retrieval import SearchScope

pytestmark = pytest.mark.anyio

S = UnitStrategy.PROVISION


def unit(uid: str, text: str, version: str = "v1", *, tenant: str | None = None,
         provision: str | None = None, path: str = "s.1") -> RetrievalUnit:  # fmt: skip
    pid = provision or f"p-{uid}"
    return RetrievalUnit(
        id=uid,
        strategy=S,
        visibility=Visibility.TENANT if tenant else Visibility.PUBLIC,
        tenant_id=tenant,
        instrument_id="i",
        version_id=version,
        provision_id=pid,
        provision_ids=(pid,),
        path=path,
        ref_path=path,
        char_start=0,
        char_end=len(text),
        text=text,
        content_hash="h",
    )


def scope(
    versions: set[str], tenant: str = "t-a", excluded: frozenset[str] = frozenset()
) -> SearchScope:
    return SearchScope(S, tenant, frozenset(versions), excluded)


async def _index(*units: RetrievalUnit) -> InMemoryRetrievalIndex:
    idx = InMemoryRetrievalIndex()
    emb = HashEmbeddings()
    await idx.add(
        list(units), await emb.embed_documents([u.index_text for u in units]), emb.model_id
    )
    return idx


async def test_out_of_scope_units_never_crowd_out_in_scope_ones() -> None:
    # The superseded version matches the query best. Post-filtering a top-1 would return
    # nothing; scoping inside the search returns the in-scope match.
    idx = await _index(
        unit("old", "records records records kept", version="v-old"),
        unit("new", "records are kept", version="v-new"),
    )
    found = await idx.lexical("records kept", scope({"v-new"}), k=1)
    assert [s.unit_id for s in found] == ["new"]
    emb = HashEmbeddings()
    dense = await idx.dense(
        await emb.embed_query("records kept"), emb.model_id, scope({"v-new"}), 1
    )
    assert [s.unit_id for s in dense] == ["new"]


async def test_tenant_units_are_visible_only_to_their_tenant() -> None:
    idx = await _index(
        unit("pub", "customer records"),
        unit("a", "customer records policy", tenant="t-a"),
        unit("b", "customer records policy", tenant="t-b"),
    )

    # Both tenants' policy versions are listed: the tenant check alone must keep b from a.
    def sc(tenant: str) -> SearchScope:
        return SearchScope(S, tenant, frozenset({"v1"}), tenant_version_ids=frozenset({"v1"}))

    found = {s.unit_id for s in await idx.lexical("customer records", sc("t-a"), 10)}
    assert found == {"pub", "a"}
    refs = {u.id for u in await idx.by_reference(["s.1"], sc("t-b"))}
    assert refs == {"pub", "b"}
    # The by-ID read filters by tenant too (INV-13): never another tenant's unit.
    assert {u.id for u in await idx.units(["pub", "a", "b", "nope"], "t-a")} == {"pub", "a"}
    # Without the tenant's policy versions in scope, tenant units aren't returned at all.
    assert {s.unit_id for s in await idx.lexical("customer records", scope({"v1"}), 10)} == {"pub"}


async def test_excluded_provisions_are_never_returned() -> None:
    idx = await _index(unit("x", "records kept", provision="replaced"), unit("y", "records"))
    sc = scope({"v1"}, excluded=frozenset({"replaced"}))
    assert [s.unit_id for s in await idx.lexical("records kept", sc, 10)] == ["y"]
    assert [u.id for u in await idx.by_reference(["s.1"], sc)] == ["y"]


async def test_bm25_prefers_rarer_terms_and_returns_nothing_for_no_match() -> None:
    idx = await _index(
        unit("common", "bank bank bank"), unit("rare", "bank licence"), unit("other", "bank")
    )
    assert (await idx.lexical("licence", scope({"v1"}), 10))[0].unit_id == "rare"
    assert await idx.lexical("zebra", scope({"v1"}), 10) == []
    assert await idx.lexical("", scope({"v1"}), 10) == []


async def test_by_reference_matches_paths_not_prefixes_of_numbers() -> None:
    idx = await _index(
        unit("a", "x", path="s.3 > (2)(a)"), unit("b", "x", path="s.30"), unit("c", "x", path="s.3")
    )
    found = [u.id for u in await idx.by_reference(["s.3"], scope({"v1"}))]
    assert sorted(found) == ["a", "c"]


async def test_adding_the_same_unit_twice_does_not_double_count() -> None:
    idx = await _index(unit("a", "records"))
    await idx.add([unit("a", "records")], None, None)
    assert len(await idx.lexical("records", scope({"v1"}), 10)) == 1


async def test_hash_embeddings_are_deterministic_and_normalised() -> None:
    emb = HashEmbeddings(dim=64)
    a, b = await emb.embed_documents(["Customer due diligence", "Customer due diligence"])
    assert a == b and len(a) == 64
    assert math.isclose(math.sqrt(sum(x * x for x in a)), 1.0)
    assert await emb.embed_query("") == [0.0] * 64
