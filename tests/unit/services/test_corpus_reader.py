"""The knowledge-store `CorpusReader` and the corpus agent tools on the ingested synthetic
corpus: as-of filtering (INV-06), amendments, drafts, and unchanged tool contracts."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from financial_docs_copilot.adapters.memory.corpus_store import InMemoryCorpusStore
from financial_docs_copilot.domain.corpus import current_versions
from financial_docs_copilot.services.corpus_reader import KnowledgeCorpusReader
from unit.services.ingestion._synthetic import sync_synthetic

pytestmark = pytest.mark.anyio

D = date.fromisoformat


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def store(tmp_path: Path) -> InMemoryCorpusStore:
    s = InMemoryCorpusStore()
    await sync_synthetic(s, tmp_path / "blobs")
    return s


async def _pid(store: InMemoryCorpusStore, key: str, path: str) -> str:
    rows = [r for r in current_versions(await store.list_versions()) if r.manifest_key == key]
    return next(p.id for p in await store.provisions(rows[0].id) if p.path == path)


async def test_provision_text_follows_the_as_of_date(store: InMemoryCorpusStore) -> None:
    reader = KnowledgeCorpusReader(store)
    v1 = await _pid(store, "syn-kyc@2024", "s.4 > 4.1")
    v2 = await _pid(store, "syn-kyc@2025", "s.4 > 4.1")
    found = await reader.provision(v1, D("2025-06-30"))
    assert found is not None and "within fourteen days" in found.text
    assert await reader.provision(v1, D("2025-07-01")) is None  # superseded
    assert await reader.provision(v2, D("2025-06-30")) is None  # not yet in force
    found = await reader.provision(v2, D("2025-07-01"))
    assert found is not None and "before establishing" in found.text


async def test_amended_provision_returns_the_notice_text(store: InMemoryCorpusStore) -> None:
    reader = KnowledgeCorpusReader(store)
    target = await _pid(store, "syn-kyc@2025", "s.6 > 6.2")
    before = await reader.provision(target, D("2025-12-31"))
    assert before is not None and "five years" in before.text
    after = await reader.provision(target, D("2026-01-01"))
    assert after is not None and "ten years" in after.text
    assert after.instrument_id == "syn-notice-01" and after.provision_id != target


async def test_full_text_includes_sub_provisions_and_slices_back(
    store: InMemoryCorpusStore,
) -> None:
    reader = KnowledgeCorpusReader(store)
    pid = await _pid(store, "syn-act@2024", "Part II > s.5")
    view = await reader.provision(pid, D("2026-01-01"))
    assert view is not None
    assert view.text.startswith("Revocation of licence\n5. (1)")
    assert view.text.endswith("within fourteen days.")
    canonical = await store.canonical_text(view.version_id)
    assert canonical is not None and canonical[view.char_start : view.char_end] == view.text


async def test_drafts_and_undated_versions_are_never_visible(store: InMemoryCorpusStore) -> None:
    reader = KnowledgeCorpusReader(store)
    draft = await _pid(store, "syn-guideline-onboarding@2026-draft", "para.2")
    assert await reader.provision(draft, D("2030-01-01")) is None
    assert await reader.definitions("remote onboarding", None, D("2030-01-01")) == []
    hits = await reader.search("live video session", [], 10, D("2030-01-01"))
    assert all(h.provision.instrument_id != "syn-guideline-onboarding" for h in hits)


async def test_definitions_ancestors_and_references(store: InMemoryCorpusStore) -> None:
    reader = KnowledgeCorpusReader(store)
    (bank,) = await reader.definitions("BANK", "syn-act", D("2026-01-01"))
    assert bank.text.startswith("“bank” means")
    assert await reader.definitions("bank", "syn-act", D("2024-01-01")) == []  # before the Act

    item = await _pid(store, "syn-act@2024", "Part III > s.6 > (2)(i)(ii)")
    chain = await reader.ancestors(item, D("2026-01-01"))
    assert [a.path for a in chain] == [
        "Part III > s.6 > (2)(i)",
        "Part III > s.6 > (2)",
        "Part III > s.6",
        "Part III",
    ]
    s8 = await _pid(store, "syn-act@2024", "Part III > s.8")
    refs = await reader.cross_references(s8, D("2026-01-01"))
    assert [(r.resolved, r.raw_text) for r in refs][-1] == (
        False,
        "section 4 of the Companies Act, 2019 (Act 992)",
    )


async def test_search_ranks_in_force_provisions_only(store: InMemoryCorpusStore) -> None:
    reader = KnowledgeCorpusReader(store)
    hits = await reader.search("transaction records years", ["syn-kyc"], 3, D("2026-02-01"))
    assert [h.rank for h in hits] == list(range(1, len(hits) + 1))
    texts = " ".join(h.provision.text for h in hits)
    assert "ten years" in texts and "five years after the transaction" not in texts


async def test_parent_of_an_amended_paragraph_never_serves_the_old_wording(
    store: InMemoryCorpusStore,
) -> None:
    """Review finding (RAG B1): s.6's full text contained 6.2's superseded "five years"."""
    reader = KnowledgeCorpusReader(store)
    parent = await _pid(store, "syn-kyc@2025", "s.6")
    before = await reader.provision(parent, D("2025-12-31"))
    assert before is not None and "five years" in before.text  # whole section before amendment
    after = await reader.provision(parent, D("2026-01-01"))
    assert after is not None and "five years" not in after.text
    assert "seven years" not in after.text  # own words only, not the children's text
    canonical = await store.canonical_text(after.version_id)
    assert canonical is not None and canonical[after.char_start : after.char_end] == after.text


async def test_search_never_returns_superseded_wording_after_an_amendment(
    store: InMemoryCorpusStore,
) -> None:
    reader = KnowledgeCorpusReader(store)
    # The KYC directive and the Notice amending its 6.2 ("five" → "ten years"). The Act's own
    # s.7 still says "five years" and is unamended, so it is left out of this check.
    hits = await reader.search(
        "transaction records years", ["syn-kyc", "syn-notice-01"], 20, D("2026-06-01")
    )
    assert hits
    assert all("five years" not in h.provision.text for h in hits)
    assert any("ten years" in h.provision.text for h in hits)
    before = await reader.search("transaction records years", ["syn-kyc"], 20, D("2025-12-31"))
    assert any("five years" in h.provision.text for h in before)  # the check isn't vacuous


async def test_amended_provision_cross_references_and_ancestors_follow_the_as_of_view(
    store: InMemoryCorpusStore,
) -> None:
    reader = KnowledgeCorpusReader(store)
    target = await _pid(store, "syn-kyc@2025", "s.6 > 6.2")
    amended = await reader.provision(target, D("2026-01-01"))
    assert amended is not None
    refs_target = await reader.cross_references(target, D("2026-01-01"))
    refs_notice = await reader.cross_references(amended.provision_id, D("2026-01-01"))
    assert refs_target == refs_notice  # the amending text's references, not the old ones
    assert await reader.ancestors(target, D("2026-01-01")) != ()


class _LowQualityStore(InMemoryCorpusStore):
    """The synthetic store, with page 1 of one version reported as unreadable OCR."""

    def __init__(self, inner: InMemoryCorpusStore, version_id: str) -> None:
        self.__dict__.update(inner.__dict__)
        self._degraded = version_id

    async def list_versions(self, instrument_id: str | None = None):  # type: ignore[no-untyped-def]
        rows = await super().list_versions(instrument_id)
        return [
            r.model_copy(update={"low_quality_pages": (1,)}) if r.id == self._degraded else r
            for r in rows
        ]


async def test_provisions_on_low_quality_ocr_pages_are_not_served(
    store: InMemoryCorpusStore,
) -> None:
    # M2 review RAG S1: a misread page must not be cited until a human checks it.
    pid = await _pid(store, "syn-kyc@2025", "s.4 > 4.1")
    assert await KnowledgeCorpusReader(store).provision(pid, D("2025-08-01")) is not None
    (row,) = [
        r for r in current_versions(await store.list_versions()) if r.manifest_key == "syn-kyc@2025"
    ]
    degraded = KnowledgeCorpusReader(_LowQualityStore(store, row.id))
    assert await degraded.provision(pid, D("2025-08-01")) is None
    assert await degraded.ancestors(pid, D("2025-08-01")) == ()


class _UnreadablePagesStore(InMemoryCorpusStore):
    """The synthetic store, with chosen pages of one version reported as unreadable OCR."""

    def __init__(self, inner: InMemoryCorpusStore, version_id: str, pages: tuple[int, ...]) -> None:
        self.__dict__.update(inner.__dict__)
        self._degraded = version_id
        self._pages = pages

    async def list_versions(self, instrument_id: str | None = None):  # type: ignore[no-untyped-def]
        rows = await super().list_versions(instrument_id)
        return [
            r.model_copy(update={"low_quality_pages": self._pages}) if r.id == self._degraded else r
            for r in rows
        ]


async def test_cross_reference_targets_are_resolved_on_the_as_of_date(
    store: InMemoryCorpusStore,
) -> None:
    """M2 review RAG S3: a target resolved at ingest is reported as resolved only if something
    citable applies on the as-of date, and then as the provision that applies."""
    reader = KnowledgeCorpusReader(store)
    kyc_61 = await _pid(store, "syn-kyc@2024", "s.6 > 6.1")
    act_s8 = await _pid(store, "syn-act@2024", "Part III > s.8")
    (ref,) = await reader.cross_references(kyc_61, D("2025-03-01"))
    assert (ref.resolved, ref.to_provision_id) == (True, act_s8)

    target = await store.get_provision(act_s8)
    assert target is not None and target.page_start is not None
    unreadable = _UnreadablePagesStore(store, target.version_id, (target.page_start,))
    (ref,) = await KnowledgeCorpusReader(unreadable).cross_references(kyc_61, D("2025-03-01"))
    assert (ref.resolved, ref.to_provision_id) == (False, None)  # nothing citable there


async def test_cross_reference_to_an_amended_provision_leads_to_the_amending_text(
    store: InMemoryCorpusStore,
) -> None:
    reader = KnowledgeCorpusReader(store)
    notice = await _pid(store, "syn-notice-01@2025", "s.1 > 1.1")
    kyc_62 = await _pid(store, "syn-kyc@2025", "s.6 > 6.2")
    applies = await reader.provision(kyc_62, D("2026-01-01"))
    assert applies is not None and applies.provision_id != kyc_62  # amended by the notice
    refs = await reader.cross_references(notice, D("2026-01-01"))
    to_kyc = next(r for r in refs if r.raw_text.startswith("Paragraph 6.2"))
    assert (to_kyc.resolved, to_kyc.to_provision_id) == (True, applies.provision_id)
