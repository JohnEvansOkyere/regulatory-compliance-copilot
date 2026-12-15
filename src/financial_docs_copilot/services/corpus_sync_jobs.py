"""Corpus sync as a background job: one at a time, idempotent, audited (M2, API `/corpus/sync`).

The job reads the manifest file when it runs, so a sync always reflects the manifest on disk.
Requests and outcomes are audit events (INV-11 spirit: an admin action that changes the shared
corpus). Logs and audit payloads carry counts, keys and hashes only (INV-15).
"""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Awaitable, Callable
from pathlib import Path

import structlog
from pydantic import JsonValue

from financial_docs_copilot.core.clock import Clock
from financial_docs_copilot.core.ids import IdGenerator
from financial_docs_copilot.domain.access import Principal
from financial_docs_copilot.domain.corpus import SyncJob, SyncOutcome, SyncReport, SyncStatus
from financial_docs_copilot.domain.runtime import AuditEventRecord
from financial_docs_copilot.ports.corpus_store import CorpusStore
from financial_docs_copilot.ports.run_recorder import RunRecorder
from financial_docs_copilot.services.ingestion.manifest import ManifestError, parse_manifest
from financial_docs_copilot.services.ingestion.sync import CorpusSync

log = structlog.get_logger(__name__)

SYSTEM_ACTOR = "system"

_ISSUES = frozenset({SyncOutcome.MISSING_FILE, SyncOutcome.HASH_MISMATCH, SyncOutcome.PARSE_FAILED})


def job_status(report: SyncReport) -> SyncStatus:
    if any(i.outcome in _ISSUES for i in report.items):
        return SyncStatus.COMPLETED_WITH_ISSUES
    return SyncStatus.SUCCEEDED


class CorpusSyncService:
    def __init__(
        self,
        store: CorpusStore,
        sync: CorpusSync,
        manifest_path: Path,
        *,
        clock: Clock,
        ids: IdGenerator,
        audit: RunRecorder | None = None,
        after_sync: Callable[[], Awaitable[object]] | None = None,
    ) -> None:
        """`after_sync` runs after every sync that didn't fail (e.g. retrieval indexing). Its
        failure is logged and never changes the job's result."""
        self._after_sync = after_sync
        self._store = store
        self._sync = sync
        self._manifest_path = manifest_path
        self._clock = clock
        self._ids = ids
        self._audit = audit
        self._tasks: set[asyncio.Task[None]] = set()

    async def recover(self) -> int:
        """Fail jobs a crash left `running` (their partial work is complete rows only)."""
        return await self._store.fail_running_jobs(
            self._clock.now(), "interrupted by a restart; run the sync again"
        )

    async def start(
        self, principal: Principal | None, idempotency_key: str | None
    ) -> tuple[SyncJob, bool]:
        """Start a sync in the background. Returns (job, created). A replayed idempotency key
        returns the earlier job with `created=False`. Raises SyncAlreadyRunning.
        `principal=None` means the system started it (startup sync)."""
        job_id = self._ids.new_id()
        requested_by = principal.user_id if principal is not None else SYSTEM_ACTOR
        job = await self._store.start_job(job_id, requested_by, idempotency_key, self._clock.now())
        if job.id != job_id:
            return job, False
        await self._record(principal, "corpus.sync.requested", job.id, {})
        task = asyncio.create_task(self._execute(job.id, principal))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return job, True

    async def run_now(self, principal: Principal | None) -> SyncJob:
        """Run a sync in the foreground (startup, scripts, tests)."""
        job, _ = await self.start(principal, None)
        await self.wait()
        found = await self._store.get_job(job.id)
        return found if found is not None else job

    async def wait(self) -> None:
        if self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def _execute(self, job_id: str, principal: Principal | None) -> None:
        report: SyncReport | None = None
        error: str | None = None
        try:
            raw = self._manifest_path.read_bytes()
            manifest = parse_manifest(raw.decode("utf-8"))
            report = await self._sync.run(manifest, hashlib.sha256(raw).hexdigest())
            status = job_status(report)
        except (ManifestError, OSError, UnicodeDecodeError) as exc:
            # Class name only: an OSError message carries server paths (security review N6).
            status, error = SyncStatus.FAILED, f"manifest problem ({type(exc).__name__})"
        except Exception as exc:  # never leave a job running
            status, error = SyncStatus.FAILED, f"internal error ({type(exc).__name__})"
            # Type only, no traceback: exception messages can quote document text (INV-15).
            log.error("corpus_sync_failed", job_id=job_id, error_type=type(exc).__name__)
        await self._store.finish_job(job_id, status, self._clock.now(), report, error)
        payload: dict[str, JsonValue] = {"status": status.value}
        if report is not None:
            payload |= {o.value: report.count(o) for o in SyncOutcome if report.count(o)}
        await self._record(principal, "corpus.sync.finished", job_id, payload)
        if self._after_sync is not None and status is not SyncStatus.FAILED:
            try:
                await self._after_sync()
            except Exception as exc:  # indexing problems must not hide a completed sync
                log.error("corpus_after_sync_failed", job_id=job_id, error_type=type(exc).__name__)
        log.info("corpus_sync_finished", job_id=job_id, **payload)

    async def _record(
        self, principal: Principal | None, event: str, job_id: str, payload: dict[str, JsonValue]
    ) -> None:
        if self._audit is None:
            return
        await self._audit.record_audit(
            AuditEventRecord(
                event_id=self._ids.new_id(),
                # The corpus is shared public data; a system-started sync has no tenant.
                tenant_id=principal.tenant_id if principal is not None else SYSTEM_ACTOR,
                actor_type="user" if principal is not None else "system",
                actor_id=principal.user_id if principal is not None else SYSTEM_ACTOR,
                event_type=event,
                entity_type="corpus_sync_job",
                entity_id=job_id,
                payload_redacted=payload,
                created_at=self._clock.now(),
            )
        )

    async def aclose(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*list(self._tasks), return_exceptions=True)
