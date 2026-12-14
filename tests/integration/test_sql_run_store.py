"""Postgres run store: tenant filtering in the query, idempotency, append-only audit (INV-13/14)."""

from __future__ import annotations

from datetime import UTC, date, datetime

import psycopg
import pytest

from financial_docs_copilot.adapters.persistence.run_store import SqlRunStore
from financial_docs_copilot.domain.access import Role
from financial_docs_copilot.domain.runs import RunRecord
from financial_docs_copilot.domain.runtime import AuditEventRecord
from financial_docs_copilot.ports.run_store import DuplicateIdempotencyKey

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

NOW = datetime(2026, 6, 30, 9, 0, tzinfo=UTC)


def _run(run_id: str, tenant: str, key: str) -> RunRecord:
    return RunRecord(
        run_id=run_id,
        tenant_id=tenant,
        task_type="qa",
        principal_id="u",
        principal_role=Role.ANALYST,
        status="running",
        graph_version="1.0.0",
        as_of=date(2026, 6, 30),
        request={"kind": "qa", "question": "q"},
        idempotency_key=key,
        request_hash="0" * 64,
        started_at=NOW,
        updated_at=NOW,
    )


async def test_tenant_filtering_and_idempotency(database_url: str) -> None:
    store = SqlRunStore.from_url(database_url)
    try:
        run_a = _run("11111111-1111-1111-1111-111111111111", "tenant-a", "key")
        await store.create_run(run_a)
        await store.create_run(_run("22222222-2222-2222-2222-222222222222", "tenant-b", "key"))
        assert await store.get_run("tenant-a", run_a.run_id) == run_a
        assert await store.get_run("tenant-b", run_a.run_id) is None
        with pytest.raises(DuplicateIdempotencyKey):
            await store.create_run(_run("33333333-3333-3333-3333-333333333333", "tenant-a", "key"))
    finally:
        await store.aclose()


async def test_audit_events_are_append_only(database_url: str) -> None:
    store = SqlRunStore.from_url(database_url)
    try:
        await store.record_audit(
            AuditEventRecord(
                event_id="evt-1",
                tenant_id="tenant-a",
                actor_type="system",
                actor_id="test",
                event_type="test.event",
                entity_type="test",
                entity_id="x",
                created_at=NOW,
            )
        )
    finally:
        await store.aclose()
    url = database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    with psycopg.connect(url, autocommit=True) as conn:
        for statement in (
            "UPDATE audit_events SET actor_id = 'tampered'",
            "DELETE FROM audit_events",
            "TRUNCATE audit_events",
        ):
            with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
                conn.execute(statement)
        (count,) = conn.execute(
            "SELECT count(*) FROM audit_events WHERE id = 'evt-1'"
        ).fetchone() or (0,)
        assert count == 1
