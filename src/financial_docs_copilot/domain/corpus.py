"""Knowledge-plane models: instruments, versions, provisions, definitions, cross-references.

See docs/DATA_MODEL.md (Knowledge plane). Everything here is pure data plus small checks, so the
same objects are used by parsing, persistence, the API and the agent tools (INV-05, INV-14).

Offsets: every `char_start`/`char_end` is a half-open range `[start, end)` into the version's
*canonical text*, the normalised page text with page furniture removed (see
`services.ingestion.canonical`). Slicing the canonical text with a provision's offsets gives back
exactly `provision.text` (M2-AT3).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from datetime import date, datetime
from enum import StrEnum
from typing import Self

from pydantic import Field, JsonValue, model_validator

from financial_docs_copilot.domain._base import DomainModel


class InstrumentType(StrEnum):
    ACT = "act"
    DIRECTIVE = "directive"
    NOTICE = "notice"
    GUIDELINE = "guideline"
    CIRCULAR = "circular"
    REGULATION = "regulation"


class VersionStatus(StrEnum):
    """The status the *source* states. Whether a version applies on a date is decided only by
    `domain.versioning.resolve_in_force` (INV-06)."""

    DRAFT = "draft"
    IN_FORCE = "in_force"
    SUPERSEDED = "superseded"
    REVOKED = "revoked"


class RelationType(StrEnum):
    SUPERSEDES = "supersedes"
    AMENDS = "amends"
    REVOKES = "revokes"
    IMPLEMENTS = "implements"


class _Offsets(DomainModel):
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=0)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.char_end < self.char_start:
            msg = "char_end must be >= char_start"
            raise ValueError(msg)
        return self


# ───────────────────────────── instruments and versions ─────────────────────────────


class Instrument(DomainModel):
    id: str
    issuer: str
    instrument_type: InstrumentType
    title: str
    reference_no: str | None = None
    jurisdiction: str
    topic_tags: tuple[str, ...] = ()


class InstrumentVersion(DomainModel):
    """One version of an instrument, as recorded in the corpus manifest.

    `effective_from` is set only when the source states the day; otherwise it is `None` and
    `effective_from_text` holds the source's exact wording (ADR-007). `effective_to` is the first
    day the version no longer applies (exclusive).
    """

    id: str
    instrument_id: str
    version_label: str
    status: VersionStatus
    verified: bool = False
    effective_from: date | None = None
    effective_from_text: str | None = None
    effective_to: date | None = None
    published_on: date | None = None
    source_url: str | None = None
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    reuse_terms: str | None = None

    @model_validator(mode="after")
    def _dates_ordered(self) -> Self:
        if (
            self.effective_from is not None
            and self.effective_to is not None
            and self.effective_to <= self.effective_from
        ):
            msg = "effective_to must be after effective_from"
            raise ValueError(msg)
        return self


class ProvisionAmendment(DomainModel):
    """One provision replaced by a partial amendment: the target version's `target_path` reads as
    the amending version's `source_path` from the relation's effective date."""

    target_path: str
    source_path: str


class VersionRelation(DomainModel):
    """`from_version_id` <relation> `to_version_id`, e.g. v2 supersedes v1, a Notice amends v2.

    Relations come only from document text, with the evidence recorded (ADR-007). `effective_on`
    is `None` when the source doesn't state the day. `provision_scope` is set for partial
    amendments.
    """

    from_version_id: str
    to_version_id: str
    relation: RelationType
    effective_on: date | None = None
    provision_scope: tuple[ProvisionAmendment, ...] | None = None
    evidence: str | None = None


# ───────────────────────────── parsed documents ─────────────────────────────


class TextSource(StrEnum):
    TEXT_LAYER = "text_layer"
    OCR = "ocr"
    HTML = "html"


# A page whose parser-reported quality is below this is listed for human review (ADR-008).
# Text-layer pages report 1.0 or 0.0; OCR pages report Tesseract's mean word confidence.
LOW_QUALITY_PAGE = 0.5


class ParsedPage(DomainModel):
    number: int = Field(ge=1)
    text: str
    source: TextSource
    quality: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Parser-reported text quality (OCR confidence); None when not measured",
    )


def low_quality_pages(pages: Sequence[ParsedPage]) -> tuple[int, ...]:
    """Numbers of the pages a human should check: unread or below `LOW_QUALITY_PAGE`."""
    return tuple(p.number for p in pages if (p.quality or 0.0) < LOW_QUALITY_PAGE)


class ParsedDocument(DomainModel):
    """Raw text per page, as a `DocumentParser` returns it. No structure yet."""

    pages: tuple[ParsedPage, ...]
    parser_name: str
    parser_version: str
    media_type: str


# ───────────────────────────── provision tree ─────────────────────────────


class ProvisionKind(StrEnum):
    SCHEDULE = "schedule"  # SCHEDULE / First Schedule / Annexure A / Appendix 2
    PART = "part"  # PART II
    SECTION = "section"  # 12.
    NUMBERED_PARAGRAPH = "numbered_paragraph"  # Paragraph 7
    CLAUSE = "clause"  # 4.2 / 4.2.1
    SUBSECTION = "subsection"  # (3)
    PARAGRAPH = "paragraph"  # (b)
    SUBPARAGRAPH = "subparagraph"  # (iii)


class Provision(_Offsets):
    """One node of the provision tree.

    `text` is the provision's *own* text: from its marker (or marginal heading) up to where its
    first child starts. Children's text is not repeated, so the spans of all provisions of a
    version never overlap. `subtree_char_end` is where the provision's last descendant ends, so
    the full text of a provision is `canonical[char_start:subtree_char_end]`.
    """

    id: str
    version_id: str
    parent_id: str | None
    kind: ProvisionKind
    path: str = Field(description="Normalised path, e.g. 'Part II > s.12 > (3)(b)'")
    label: str = Field(description="The marker as written, e.g. 'PART II', '12.', '(b)'")
    heading: str | None = None
    text: str
    page_start: int = Field(ge=1)
    page_end: int = Field(ge=1)
    subtree_char_end: int = Field(ge=0)
    depth: int = Field(ge=0)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class FlagReason(StrEnum):
    FRONT_MATTER = "front_matter"  # title, long title, enacting formula: before the first marker
    UNPLACED_TEXT = "unplaced_text"


class FlaggedSpan(_Offsets):
    """Body text that belongs to no provision. Listed in the ingestion report (M2-AT1, AT7)."""

    version_id: str
    page: int = Field(ge=1)
    reason: FlagReason


class AnomalyReason(StrEnum):
    OUT_OF_SEQUENCE_MARKER = "out_of_sequence_marker"  # looked like a marker, kept as body text
    NUMBERING_GAP = "numbering_gap"  # accepted, but numbers were skipped
    UNEXPECTED_FIRST_NUMBER = "unexpected_first_number"


class SegmentationAnomaly(DomainModel):
    """Something a human should glance at. The text stays in a provision; nothing is dropped."""

    version_id: str
    char_start: int = Field(ge=0)
    page: int = Field(ge=1)
    reason: AnomalyReason
    detail: str


class Definition(_Offsets):
    id: str
    version_id: str
    term: str
    provision_id: str
    scope_provision_id: str | None = Field(
        default=None, description="None = applies to the whole instrument"
    )
    text: str


class CrossReference(_Offsets):
    """A reference made by a provision's text, resolved to a provision where possible.

    `target_instrument_id` is the citing instrument for internal references and `None` for an
    instrument that isn't in the corpus (then `external_instrument_ref` holds what the text
    says, e.g. 'Act 992'). `target_ref` is the normalised path without the Part prefix,
    e.g. 's.6 > (2)(i)'. Unresolved references keep `to_provision_id=None` and are reported.
    """

    id: str
    version_id: str
    from_provision_id: str
    raw_text: str
    target_instrument_id: str | None
    external_instrument_ref: str | None = None
    target_version_hint: str | None = None
    target_ref: str
    to_provision_id: str | None = None

    @property
    def resolved(self) -> bool:
        return self.to_provision_id is not None


# ───────────────────────────── ingestion state machine ─────────────────────────────


class IngestionState(StrEnum):
    REGISTERED = "registered"
    FETCHED = "fetched"
    PARSED = "parsed"
    INDEXED = "indexed"
    OBLIGATIONS_SUGGESTED = "obligations_suggested"
    OBLIGATIONS_VERIFIED = "obligations_verified"
    FAILED_RETRYABLE = "failed_retryable"
    FAILED_TERMINAL = "failed_terminal"
    NEEDS_MANUAL_REVIEW = "needs_manual_review"


_FAILURES = frozenset(
    {
        IngestionState.FAILED_RETRYABLE,
        IngestionState.FAILED_TERMINAL,
        IngestionState.NEEDS_MANUAL_REVIEW,
    }
)

INGESTION_TRANSITIONS: dict[IngestionState, frozenset[IngestionState]] = {
    IngestionState.REGISTERED: frozenset({IngestionState.FETCHED}) | _FAILURES,
    IngestionState.FETCHED: frozenset({IngestionState.PARSED}) | _FAILURES,
    IngestionState.PARSED: frozenset({IngestionState.INDEXED}) | _FAILURES,
    IngestionState.INDEXED: frozenset({IngestionState.OBLIGATIONS_SUGGESTED}) | _FAILURES,
    IngestionState.OBLIGATIONS_SUGGESTED: frozenset({IngestionState.OBLIGATIONS_VERIFIED})
    | _FAILURES,
    IngestionState.OBLIGATIONS_VERIFIED: frozenset(),
    # A retryable failure goes back to the start; the pipeline is idempotent (M2-AT5).
    IngestionState.FAILED_RETRYABLE: frozenset(
        {IngestionState.REGISTERED, IngestionState.FAILED_TERMINAL}
    ),
    IngestionState.FAILED_TERMINAL: frozenset(),
    # A human resolves the problem, then ingestion starts again.
    IngestionState.NEEDS_MANUAL_REVIEW: frozenset({IngestionState.REGISTERED}),
}


class InvalidTransitionError(ValueError):
    pass


def transition(current: IngestionState, target: IngestionState) -> IngestionState:
    """Return `target` if the move is allowed, else raise. Never skips a step silently."""
    if target not in INGESTION_TRANSITIONS[current]:
        msg = f"ingestion state cannot move from {current} to {target}"
        raise InvalidTransitionError(msg)
    return target


# ───────────────────────────── stored versions and sync ─────────────────────────────


class ManifestRelation(DomainModel):
    """A relation as the manifest states it, pointing at another version by manifest key
    (`<instrument_id>@<version_label>`). The target may not be in the corpus yet."""

    relation: RelationType
    target_key: str
    evidence: str | None = None
    effective_on: date | None = None
    provision_scope: tuple[ProvisionAmendment, ...] | None = None


class VersionMetadata(DomainModel):
    """What the manifest says about a version. Stored append-only: a change (e.g. the owner
    sets `verified: true`) adds a new record and never edits the old one (INV-14)."""

    version_label: str
    status: VersionStatus
    verified: bool = False
    effective_from: date | None = None
    effective_from_text: str | None = None
    effective_to: date | None = None
    published_on: date | None = None
    source_url: str | None = None
    allowed_domain: str | None = None
    reuse_terms: str | None = None
    relations: tuple[ManifestRelation, ...] = ()
    notes: tuple[str, ...] = Field(default=(), description="The manifest's `unverified` notes")
    manifest_entry: dict[str, JsonValue] = Field(
        default_factory=dict, description="The full manifest entry as recorded, for audit"
    )

    def fingerprint(self) -> str:
        """Hash of the content, independent of key order (Postgres JSONB reorders keys)."""
        canonical = json.dumps(
            self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        return hashlib.sha256(canonical.encode()).hexdigest()


class VersionRecord(DomainModel):
    """A stored version: immutable content (one file, by hash) plus its current metadata.

    `id` is derived from (manifest key, sha256), so re-syncing the same file finds the same row,
    and a changed file creates a new row (M2-AT5). A version with no file yet (listed in the
    manifest but not obtained) has `sha256=None`; it still takes part in `resolve_in_force`.
    """

    id: str
    instrument_id: str
    manifest_key: str
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    storage_key: str | None = None
    media_type: str | None = None
    parser_name: str | None = None
    parser_version: str | None = None
    created_at: datetime
    metadata: VersionMetadata
    metadata_recorded_at: datetime
    metadata_seq: int = Field(
        ge=0,
        description=(
            "Store-wide order of the newest metadata entry. The row of a manifest key that a "
            "sync resolved last has the highest value, so it is the current row"
        ),
    )
    ingestion_state: IngestionState
    page_count: int = 0
    low_quality_pages: tuple[int, ...] = ()
    provision_count: int = 0
    flagged_count: int = 0
    anomaly_count: int = 0
    unresolved_reference_count: int = 0

    def as_instrument_version(self) -> InstrumentVersion:
        m = self.metadata
        return InstrumentVersion(
            id=self.id,
            instrument_id=self.instrument_id,
            version_label=m.version_label,
            status=m.status,
            verified=m.verified,
            effective_from=m.effective_from,
            effective_from_text=m.effective_from_text,
            effective_to=m.effective_to,
            published_on=m.published_on,
            source_url=m.source_url,
            sha256=self.sha256,
            reuse_terms=m.reuse_terms,
        )


def current_versions(records: Sequence[VersionRecord]) -> list[VersionRecord]:
    """The current row per manifest key: the one a sync resolved last (older rows are kept,
    never deleted).

    Every sync appends a metadata entry to the row it resolves when that row isn't already
    current, so "last resolved" is the row with the newest metadata entry. Insertion time alone
    would be wrong: re-pinning an earlier file, or a host without OCR re-using the pre-OCR row,
    must make that row current again (M2 review B1).
    """
    latest: dict[str, VersionRecord] = {}
    for r in records:
        seen = latest.get(r.manifest_key)
        if seen is None or (r.metadata_seq, r.id) > (seen.metadata_seq, seen.id):
            latest[r.manifest_key] = r
    return sorted(latest.values(), key=lambda r: (r.instrument_id, r.manifest_key))


# A version's text can be read once parsing has produced a provision tree.
READABLE_STATES = frozenset(
    {
        IngestionState.PARSED,
        IngestionState.INDEXED,
        IngestionState.OBLIGATIONS_SUGGESTED,
        IngestionState.OBLIGATIONS_VERIFIED,
    }
)


def ingestion_issue(record: VersionRecord) -> str | None:
    """Why a stored row's text can't be relied on, or None.

    A row with no file yet (`sha256` None) is unreadable too: it still ends the versions it
    supersedes (`resolve_in_force` checks endings first), but it is never reported as in force
    with nothing behind it. Low-quality OCR pages are handled per provision
    (`provision_on_low_quality_page`).
    """
    if record.sha256 is None:
        return "no file has been obtained for this version"
    if record.ingestion_state not in READABLE_STATES:
        return f"ingestion state is {record.ingestion_state.value}"
    if record.provision_count == 0:
        return "no provisions were found in the stored text"
    return None


def provision_on_low_quality_page(provision: Provision, low_pages: Sequence[int]) -> bool:
    """The provision's own text touches a page whose OCR quality is below the threshold, so
    its words may be misread and it must not be cited until a human checks it (RAG S1)."""
    return any(provision.page_start <= n <= provision.page_end for n in low_pages)


def build_catalogue(
    records: Sequence[VersionRecord],
) -> tuple[list[InstrumentVersion], list[VersionRelation]]:
    """Versions and relations for `resolve_in_force`, from the current rows.

    Relation targets are manifest keys; they are mapped to row IDs. A target that isn't in the
    corpus keeps its key as the ID, so it simply matches nothing.
    """
    current = current_versions(records)
    by_key = {r.manifest_key: r.id for r in current}
    versions = [r.as_instrument_version() for r in current]
    relations = [
        VersionRelation(
            from_version_id=r.id,
            to_version_id=by_key.get(rel.target_key, rel.target_key),
            relation=rel.relation,
            effective_on=rel.effective_on,
            provision_scope=rel.provision_scope,
            evidence=rel.evidence,
        )
        for r in current
        for rel in r.metadata.relations
    ]
    return versions, relations


class SyncOutcome(StrEnum):
    CREATED = "created"  # new content row (first ingest, or the file changed)
    METADATA_UPDATED = "metadata_updated"  # same file, manifest entry changed
    # An already-stored, non-current row became current again (e.g. the pin was reverted to an
    # earlier file); its metadata is re-recorded so it is the row a sync resolved last.
    REACTIVATED = "reactivated"
    UNCHANGED = "unchanged"
    REGISTERED_WITHOUT_FILE = "registered_without_file"  # listed, not obtained yet
    MISSING_FILE = "missing_file"  # a hash is pinned but the file isn't available
    HASH_MISMATCH = "hash_mismatch"
    PARSE_FAILED = "parse_failed"


class SyncItem(DomainModel):
    manifest_key: str
    outcome: SyncOutcome
    version_id: str | None = None
    ingestion_state: IngestionState | None = None
    detail: str | None = None
    provision_count: int = 0
    flagged_count: int = 0
    anomaly_count: int = 0
    unresolved_reference_count: int = 0
    low_quality_pages: tuple[int, ...] = ()


class SyncReport(DomainModel):
    manifest_sha256: str
    pipeline_version: str
    items: tuple[SyncItem, ...]
    warnings: tuple[str, ...] = ()

    def count(self, outcome: SyncOutcome) -> int:
        return sum(1 for i in self.items if i.outcome is outcome)


class SyncStatus(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"  # every entry ingested, unchanged or registered without a file
    COMPLETED_WITH_ISSUES = "completed_with_issues"  # some entries failed; the rest are stored
    FAILED = "failed"  # the sync itself failed (e.g. invalid manifest); nothing new stored


class SyncJob(DomainModel):
    id: str
    status: SyncStatus
    requested_by: str
    idempotency_key: str | None = None
    started_at: datetime
    ended_at: datetime | None = None
    report: SyncReport | None = None
    error: str | None = None
