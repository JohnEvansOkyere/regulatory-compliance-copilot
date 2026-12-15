"""Context expansion (RAG_DESIGN §2.7): for each hit, its heading path, the definitions that
apply to it, and one hop of cross-references, within a budget and deduplicated by provision.

Every context item passes the same as-of rules as a hit (`effective_provision`): a definition
from an amended clause, or a reference whose target isn't in force on the date, is left out
(INV-08; M2 review RAG S3 for the retrieval path).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from financial_docs_copilot.domain.corpus import Provision, VersionRecord
from financial_docs_copilot.domain.evidence import EvidenceItem
from financial_docs_copilot.domain.provenance import Provenance
from financial_docs_copilot.domain.retrieval import RetrievalUnit, RetrievedEvidence
from financial_docs_copilot.ports.corpus_store import CorpusStore
from financial_docs_copilot.services.corpus_reader import CorpusScope, effective_provision
from financial_docs_copilot.services.retrieval.units import breadcrumb


@dataclass
class _Cache:
    provisions: dict[str, Sequence[Provision]] = field(default_factory=dict)
    records: dict[str, VersionRecord | None] = field(default_factory=dict)
    canonical: dict[str, str | None] = field(default_factory=dict)


class ContextBuilder:
    def __init__(self, store: CorpusStore, scope: CorpusScope, trace_id: str) -> None:
        self._store = store
        self._scope = scope
        self._trace_id = trace_id
        self._cache = _Cache()

    async def provisions(self, version_id: str) -> Sequence[Provision]:
        if version_id not in self._cache.provisions:
            self._cache.provisions[version_id] = await self._store.provisions(version_id)
        return self._cache.provisions[version_id]

    async def record(self, version_id: str) -> VersionRecord | None:
        if version_id not in self._cache.records:
            self._cache.records[version_id] = await self._store.get_version(version_id)
        return self._cache.records[version_id]

    async def canonical(self, version_id: str) -> str | None:
        if version_id not in self._cache.canonical:
            self._cache.canonical[version_id] = await self._store.canonical_text(version_id)
        return self._cache.canonical[version_id]

    async def _provenance(
        self, instrument_id: str, version_id: str, provision_id: str, path: str,
        page: int | None, start: int, end: int,
    ) -> Provenance:  # fmt: skip
        record = await self.record(version_id)
        parser = None
        if record is not None and record.parser_name:
            parser = f"{record.parser_name} {record.parser_version or ''}".strip()
        return Provenance(
            instrument_id=instrument_id,
            version_id=version_id,
            provision_id=provision_id,
            provision_path=path,
            page=page,
            char_start=start,
            char_end=end,
            parser=parser,
        )

    async def hit_evidence(self, unit: RetrievalUnit) -> EvidenceItem:
        return EvidenceItem(
            evidence_id=f"ev-{unit.id}",
            provenance=await self._provenance(
                unit.instrument_id,
                unit.version_id,
                unit.provision_id,
                unit.path,
                unit.page,
                unit.char_start,
                unit.char_end,
            ),
            text=unit.text,
            retrieval_trace_id=self._trace_id,
        )

    async def location(self, unit: RetrievalUnit) -> tuple[str | None, tuple[str, ...]]:
        """The unit's provision heading and its ancestors' labels and headings."""
        by_id = {p.id: p for p in await self.provisions(unit.version_id)}
        p = by_id.get(unit.provision_id)
        if p is None:
            return None, ()
        return p.heading, breadcrumb(p, by_id)

    async def _definitions(
        self, unit: RetrievalUnit, rank: int, taken: set[str]
    ) -> list[RetrievedEvidence]:
        out: list[RetrievedEvidence] = []
        by_id = {p.id: p for p in await self.provisions(unit.version_id)}
        hit = by_id.get(unit.provision_id)
        text = unit.text.lower()
        for d in await self._store.definitions([unit.version_id]):
            if d.provision_id in taken or d.provision_id == unit.provision_id:
                continue
            if not re.search(rf"(?<![a-z0-9]){re.escape(d.term.lower())}(?![a-z0-9])", text):
                continue
            if d.scope_provision_id is not None:
                scope_p = by_id.get(d.scope_provision_id)
                if (
                    scope_p is None
                    or hit is None
                    or not (
                        scope_p.char_start <= hit.char_start
                        and hit.char_end <= scope_p.subtree_char_end
                    )
                ):
                    continue
            source = by_id.get(d.provision_id)
            if source is None:
                continue
            effective = await effective_provision(
                self._store, source, self._scope, self._cache.provisions
            )
            if effective is None or not effective.full or effective.replaced:
                continue
            canonical = await self.canonical(d.version_id)
            if canonical is None:
                continue
            taken.add(d.provision_id)
            out.append(
                RetrievedEvidence(
                    evidence=EvidenceItem(
                        evidence_id=f"ev-def-{d.id}",
                        provenance=await self._provenance(
                            unit.instrument_id,
                            d.version_id,
                            d.provision_id,
                            source.path,
                            source.page_start,
                            d.char_start,
                            d.char_end,
                        ),
                        text=canonical[d.char_start : d.char_end],
                        retrieval_trace_id=self._trace_id,
                    ),
                    role="definition",
                    rank=rank,
                    via=unit.provision_id,
                )
            )
        return out

    async def _cross_references(
        self, unit: RetrievalUnit, rank: int, taken: set[str]
    ) -> list[RetrievedEvidence]:
        out: list[RetrievedEvidence] = []
        for ref in await self._store.cross_references_from(unit.provision_id):
            target_id = ref.to_provision_id
            if target_id is None or target_id in taken or target_id == unit.provision_id:
                continue
            target = await self._store.get_provision(target_id)
            if target is None:
                continue
            # Resolved at ingest against some version; re-checked against the as-of date here.
            effective = await effective_provision(
                self._store, target, self._scope, self._cache.provisions
            )
            if effective is None:
                continue
            p = effective.provision
            canonical = await self.canonical(p.version_id)
            if canonical is None:
                continue
            end = p.subtree_char_end if effective.full else p.char_end
            instrument_id = self._scope.instrument_of.get(p.version_id)
            if instrument_id is None:
                continue
            taken.add(target_id)
            taken.add(p.id)
            out.append(
                RetrievedEvidence(
                    evidence=EvidenceItem(
                        evidence_id=f"ev-xref-{p.id}",
                        provenance=await self._provenance(
                            instrument_id,
                            p.version_id,
                            p.id,
                            p.path,
                            p.page_start,
                            p.char_start,
                            end,
                        ),
                        text=canonical[p.char_start : end],
                        retrieval_trace_id=self._trace_id,
                    ),
                    role="cross_reference",
                    rank=rank,
                    via=unit.provision_id,
                )
            )
        return out

    async def expand(
        self, hits: Sequence[tuple[int, RetrievalUnit]], max_items: int
    ) -> list[RetrievedEvidence]:
        """Definitions, then cross-references, for hits in rank order, until `max_items`.
        Provisions already among the hits are never repeated as context."""
        taken = {u.provision_id for _, u in hits}
        out: list[RetrievedEvidence] = []
        for rank, unit in hits:
            if len(out) >= max_items:
                break
            out.extend(await self._definitions(unit, rank, taken))
            out.extend(await self._cross_references(unit, rank, taken))
        return out[:max_items]
