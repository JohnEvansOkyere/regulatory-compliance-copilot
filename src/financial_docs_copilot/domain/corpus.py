"""Knowledge-plane models: instruments, versions, provisions, definitions, cross-references.

See docs/DATA_MODEL.md (Knowledge plane). Everything here is pure data plus small checks, so the
same objects are used by parsing, persistence, the API and the agent tools (INV-05, INV-14).

Offsets: every `char_start`/`char_end` is a half-open range `[start, end)` into the version's
*canonical text*, the normalised page text with page furniture removed (see
`services.ingestion.canonical`). Slicing the canonical text with a provision's offsets gives back
exactly `provision.text` (M2-AT3).
"""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from typing import Self

from pydantic import Field, model_validator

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


class ParsedDocument(DomainModel):
    """Raw text per page, as a `DocumentParser` returns it. No structure yet."""

    pages: tuple[ParsedPage, ...]
    parser_name: str
    parser_version: str
    media_type: str


# ───────────────────────────── provision tree ─────────────────────────────


class ProvisionKind(StrEnum):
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
