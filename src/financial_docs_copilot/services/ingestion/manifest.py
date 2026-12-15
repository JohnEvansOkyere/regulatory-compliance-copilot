"""Corpus manifest: schema validation and conversion (`data/corpus/manifest.yaml`, ADR-007).

The schema forbids unknown fields, so a misspelt key is an error rather than silently ignored
(INV-07 spirit). Values are never filled in or corrected here (INV-04): a missing date stays
missing. Aliases used to recognise other instruments in cross-references are derived only from
each instrument's official `title` and `reference_no`, plus any explicit `aliases`.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date
from pathlib import Path, PurePosixPath
from typing import Literal, Self
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError, model_validator

from financial_docs_copilot.domain.corpus import (
    Instrument,
    InstrumentType,
    ManifestRelation,
    ProvisionAmendment,
    RelationType,
    VersionMetadata,
    VersionStatus,
)


class ManifestError(ValueError):
    """The manifest file is unreadable or invalid. Nothing is ingested from it."""


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ManifestScope(_Strict):
    target_path: str
    source_path: str


class ManifestRelationEntry(_Strict):
    type: RelationType
    target: str = Field(pattern=r"^[a-z0-9][a-z0-9\-]*@.+$")
    evidence: str | None
    effective_on: date | None = None
    provision_scope: list[ManifestScope] | None = None


class ManifestVersion(_Strict):
    version_label: str = Field(min_length=1)
    status: VersionStatus
    verified: bool
    effective_from: date | None = None
    effective_from_text: str | None = None
    effective_to: date | None = None
    assented_on: date | None = None
    assented_on_text: str | None = None
    published_on: date | None = None
    published_text: str | None = None
    source_url: str | None
    allowed_domain: str
    local_path: str | None = None
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    pages: int | None = Field(default=None, ge=1)
    text_layer: Literal["full", "partial", "none"] | None = None
    reuse_terms: str | None = None
    relations: list[ManifestRelationEntry] = Field(default_factory=list)
    unverified: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _checks(self) -> Self:
        if self.source_url is not None:
            parts = urlsplit(self.source_url)
            if parts.scheme != "https":
                msg = f"source_url must use https: {self.source_url}"
                raise ValueError(msg)
            if parts.hostname != self.allowed_domain:
                msg = f"source_url host {parts.hostname!r} is not allowed_domain"
                raise ValueError(msg)
        if self.local_path is not None:
            pure = PurePosixPath(self.local_path)
            if pure.is_absolute() or ".." in pure.parts:
                msg = f"local_path must be relative with no '..': {self.local_path}"
                raise ValueError(msg)
        if self.local_path is not None and self.sha256 is None:
            msg = "a local_path needs a pinned sha256"
            raise ValueError(msg)
        return self


class ManifestInstrument(_Strict):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9\-]*$")
    issuer: str
    administered_by: str | None = None
    instrument_type: InstrumentType
    title: str
    reference_no: str | None
    jurisdiction: str
    topic_tags: list[str] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    versions: list[ManifestVersion] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_labels(self) -> Self:
        labels = [v.version_label for v in self.versions]
        if len(labels) != len(set(labels)):
            msg = f"{self.id}: duplicate version_label"
            raise ValueError(msg)
        return self


class ManifestPending(_Strict):
    id: str
    title: str
    reason: str


class Manifest(_Strict):
    schema_version: Literal[1]
    instruments: list[ManifestInstrument]
    pending: list[ManifestPending] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_ids(self) -> Self:
        ids = [i.id for i in self.instruments]
        if len(ids) != len(set(ids)):
            msg = "duplicate instrument id"
            raise ValueError(msg)
        return self


def manifest_key(instrument_id: str, version_label: str) -> str:
    return f"{instrument_id}@{version_label}"


def parse_manifest(text: str) -> Manifest:
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        msg = f"manifest is not valid YAML: {type(exc).__name__}"
        raise ManifestError(msg) from exc
    except ValueError as exc:  # YAML builds dates itself: 2020-02-30 raises here
        msg = f"manifest has an invalid value: {exc}"
        raise ManifestError(msg) from exc
    try:
        return Manifest.model_validate(data)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:10]
        )
        msg = f"manifest is invalid: {problems}"
        raise ManifestError(msg) from exc


def load_manifest(path: Path) -> Manifest:
    try:
        return parse_manifest(path.read_text(encoding="utf-8"))
    except OSError as exc:
        msg = f"cannot read manifest {path.name}: {type(exc).__name__}"
        raise ManifestError(msg) from exc


def resolve_local_path(base_dir: Path, local_path: str) -> Path:
    """`base_dir / local_path`, refusing anything that escapes `base_dir` (e.g. via symlinks)."""
    base = base_dir.resolve()
    target = (base / local_path).resolve()
    if not target.is_relative_to(base):
        msg = f"local_path escapes the corpus directory: {local_path}"
        raise ManifestError(msg)
    return target


def to_instrument(entry: ManifestInstrument) -> Instrument:
    return Instrument(
        id=entry.id,
        issuer=entry.issuer,
        instrument_type=entry.instrument_type,
        title=entry.title,
        reference_no=entry.reference_no,
        jurisdiction=entry.jurisdiction,
        topic_tags=tuple(entry.topic_tags),
    )


def to_metadata(entry: ManifestVersion) -> VersionMetadata:
    raw: dict[str, JsonValue] = entry.model_dump(mode="json", exclude_none=True)
    return VersionMetadata(
        version_label=entry.version_label,
        status=entry.status,
        verified=entry.verified,
        effective_from=entry.effective_from,
        effective_from_text=entry.effective_from_text,
        effective_to=entry.effective_to,
        published_on=entry.published_on,
        source_url=entry.source_url,
        allowed_domain=entry.allowed_domain,
        reuse_terms=entry.reuse_terms,
        relations=tuple(
            ManifestRelation(
                relation=r.type,
                target_key=r.target,
                evidence=r.evidence,
                effective_on=r.effective_on,
                provision_scope=(
                    tuple(
                        ProvisionAmendment(target_path=s.target_path, source_path=s.source_path)
                        for s in r.provision_scope
                    )
                    if r.provision_scope is not None
                    else None
                ),
            )
            for r in entry.relations
        ),
        notes=tuple(entry.unverified),
        manifest_entry=raw,
    )


_ACT_REF = re.compile(r"\(\s*(Act\s+\d{1,5})\s*\)")
_TRAILING_REF = re.compile(r"\s*\(\s*Act\s+\d{1,5}\s*\)\s*$")
_TRAILING_YEAR = re.compile(r",?\s*\d{4}\s*$")


def derive_aliases(manifest: Manifest) -> tuple[dict[str, str], list[str]]:
    """Phrases that name each instrument in other documents' text → instrument ID.

    Sources: `reference_no` when it is an Act number, an "(Act N)" in the title, the title
    without its trailing year and Act number, and explicit `aliases`. An alias claimed by two
    instruments is dropped and reported, never guessed.
    """
    claims: dict[str, set[str]] = {}
    for inst in manifest.instruments:
        candidates = set(inst.aliases)
        if inst.reference_no and re.fullmatch(r"Act\s+\d{1,5}", inst.reference_no):
            candidates.add(" ".join(inst.reference_no.split()))
        if m := _ACT_REF.search(inst.title):
            candidates.add(" ".join(m.group(1).split()))
        short = _TRAILING_YEAR.sub("", _TRAILING_REF.sub("", inst.title)).strip().strip('"')
        if len(short.split()) >= 2:
            candidates.add(short)
        for alias in candidates:
            claims.setdefault(alias, set()).add(inst.id)
    aliases = {a: next(iter(ids)) for a, ids in claims.items() if len(ids) == 1}
    conflicts = sorted(f"{a}: {sorted(ids)}" for a, ids in claims.items() if len(ids) > 1)
    return dict(sorted(aliases.items())), conflicts


def allowed_domains(config: Mapping[str, object]) -> frozenset[str]:
    domains = config.get("allowed_domains")
    if not isinstance(domains, list) or not all(isinstance(d, str) for d in domains):
        msg = "config/corpus.yaml: allowed_domains must be a list of host names"
        raise ManifestError(msg)
    return frozenset(d.lower() for d in domains)
