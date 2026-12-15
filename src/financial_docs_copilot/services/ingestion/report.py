"""Ingestion report (M2-AT7, AT8): per instrument version, what was read and what needs a human.

Counts, hashes and statuses only, never document text (INV-15). Every number is measured from
the stored rows. Nothing here says how *accurate* the provision tree is: there are no gold
labels for the real corpus, so counts of flagged spans and anomalies are review workload, not
error rates (INV-17).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from financial_docs_copilot.domain.corpus import (
    LOW_QUALITY_PAGE,
    SyncReport,
    TextSource,
    build_catalogue,
    current_versions,
)
from financial_docs_copilot.domain.versioning import resolve_in_force
from financial_docs_copilot.ports.corpus_store import CorpusStore


@dataclass(frozen=True)
class ReportRow:
    manifest_key: str
    outcome: str
    sha256_prefix: str | None
    parser: str | None
    ingestion_state: str | None
    pages: int
    ocr_pages: int
    ocr_mean_quality: float | None
    low_quality_pages: tuple[int, ...]
    provisions: int
    provisions_by_kind: dict[str, int]
    definitions: int
    flagged_spans: int
    flagged_chars: int
    body_chars: int
    anomalies: int
    cross_references: int
    unresolved_references: int
    in_force_status: str  # in_force | needs_review:<reason> | excluded:<reason> | not_listed
    detail: str | None


async def build_report(store: CorpusStore, sync: SyncReport, as_of: date) -> list[ReportRow]:
    records = current_versions(await store.list_versions())
    by_key = {r.manifest_key: r for r in records}
    versions, relations = build_catalogue(records)
    resolution = resolve_in_force(versions, relations, {r.instrument_id for r in records}, as_of)
    status: dict[str, str] = {v.version_id: "in_force" for v in resolution.in_force}
    status |= {i.version_id: f"needs_review:{i.reason.value}" for i in resolution.needs_review}
    status |= {e.version_id: f"excluded:{e.reason.value}" for e in resolution.excluded}

    rows: list[ReportRow] = []
    for item in sync.items:
        record = by_key.get(item.manifest_key)
        if record is None:
            rows.append(_empty_row(item.manifest_key, item.outcome.value, item.detail))
            continue
        pages = await store.pages(record.id)
        ocr = [p for p in pages if p.source is TextSource.OCR]
        provisions = await store.provisions(record.id)
        flagged = await store.flagged_spans(record.id)
        references = [r for p in provisions for r in await store.cross_references_from(p.id)]
        definitions = await store.definitions([record.id])
        text = await store.canonical_text(record.id) or ""
        rows.append(
            ReportRow(
                manifest_key=item.manifest_key,
                outcome=item.outcome.value,
                sha256_prefix=record.sha256[:12] if record.sha256 else None,
                parser=record.parser_name,
                ingestion_state=record.ingestion_state.value,
                pages=len(pages),
                ocr_pages=len(ocr),
                ocr_mean_quality=(
                    round(sum(p.quality or 0.0 for p in ocr) / len(ocr), 3) if ocr else None
                ),
                low_quality_pages=record.low_quality_pages,
                provisions=len(provisions),
                provisions_by_kind=dict(Counter(p.kind.value for p in provisions)),
                definitions=len(definitions),
                flagged_spans=len(flagged),
                flagged_chars=sum(f.char_end - f.char_start for f in flagged),
                body_chars=len(text),
                anomalies=record.anomaly_count,
                cross_references=len(references),
                unresolved_references=sum(1 for r in references if not r.resolved),
                in_force_status=status.get(record.id, "not_listed"),
                detail=item.detail,
            )
        )
    return rows


def _empty_row(key: str, outcome: str, detail: str | None) -> ReportRow:
    return ReportRow(
        manifest_key=key, outcome=outcome, sha256_prefix=None, parser=None,
        ingestion_state=None, pages=0, ocr_pages=0, ocr_mean_quality=None,
        low_quality_pages=(), provisions=0, provisions_by_kind={}, definitions=0,
        flagged_spans=0, flagged_chars=0, body_chars=0, anomalies=0, cross_references=0,
        unresolved_references=0, in_force_status="not_stored", detail=detail,
    )  # fmt: skip


def render_markdown(
    rows: Sequence[ReportRow], *, manifest_sha256: str, pipeline_version: str, ocr: str | None,
    as_of: date, generated_on: date, warnings: Sequence[str] = (),
) -> str:  # fmt: skip
    ingested = [r for r in rows if r.provisions > 0]
    lines = [
        "# M2 real-corpus ingestion report",
        "",
        f"- Generated: {generated_on.isoformat()} by `scripts/corpus_report.py`",
        f"- Manifest sha256: `{manifest_sha256[:16]}…`; pipeline `{pipeline_version}`; "
        f"OCR engine: {ocr or 'none installed'}",
        f"- In-force status as of {as_of.isoformat()} (`resolve_in_force`)",
        f"- Versions with at least one provision: **{len(ingested)}** of {len(rows)}",
        "",
        "Counts only, measured from the stored rows. Flagged characters are text outside every "
        "provision (front matter, contents tables). Anomalies are marker-like lines kept as "
        "text for a human to check. **None of these numbers is an accuracy measure**: the real "
        "corpus has no gold labels yet. Every entry is `verified: false` until the owner "
        "checks the manifest, so none is treated as in force (ADR-007).",
        "",
        "| Version | Outcome | State | Pages (OCR) | OCR quality | Low-quality pages | "
        "Provisions | Definitions | Flagged chars | Anomalies | Refs (unresolved) | In force |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        share = f"{r.flagged_chars} ({r.flagged_chars / r.body_chars:.0%})" if r.body_chars else "0"
        lines.append(
            f"| `{r.manifest_key}` | {r.outcome} | {r.ingestion_state or '-'} | "
            f"{r.pages} ({r.ocr_pages}) | "
            f"{r.ocr_mean_quality if r.ocr_mean_quality is not None else '-'} | "
            f"{_pages(r.low_quality_pages)} | {r.provisions} | {r.definitions} | {share} | "
            f"{r.anomalies} | {r.cross_references} ({r.unresolved_references}) | "
            f"{r.in_force_status} |"
        )
    lines += ["", "## Provisions by kind", ""]
    for r in ingested:
        kinds = ", ".join(f"{k} {n}" for k, n in sorted(r.provisions_by_kind.items()))
        lines.append(f"- `{r.manifest_key}` ({r.parser}): {kinds}")
    notes = [r for r in rows if r.detail]
    if notes or warnings:
        lines += ["", "## Notes", ""]
        lines += [f"- `{r.manifest_key}`: {r.detail}" for r in notes]
        lines += [f"- {w}" for w in warnings]
    lines += [
        "",
        f"Low-quality page threshold: {LOW_QUALITY_PAGE} (text-layer pages report 1.0 or 0.0; "
        "OCR pages report the engine's mean word confidence, which is not an accuracy).",
        "",
    ]
    return "\n".join(lines)


def _pages(numbers: Sequence[int]) -> str:
    if not numbers:
        return "-"
    shown = ", ".join(map(str, numbers[:8]))
    return shown + (f" … ({len(numbers)} pages)" if len(numbers) > 8 else "")
