"""The knowledge plane on Postgres (M2, Alembic 0003): the SQL store returns exactly what the
in-memory store returns, re-sync is a no-op (M2-AT5), stored rows can't be changed or deleted
(INV-14), and only one sync job runs at a time."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pytest

from financial_docs_copilot.adapters.memory.corpus_store import InMemoryCorpusStore
from financial_docs_copilot.adapters.persistence.corpus_store import SqlCorpusStore
from financial_docs_copilot.domain.corpus import SyncOutcome, SyncStatus
from financial_docs_copilot.ports.corpus_store import SyncAlreadyRunning
from unit.services.ingestion._synthetic import sync_synthetic

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

AT = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)


@pytest.fixture
async def sql_store(database_url: str) -> AsyncIterator[SqlCorpusStore]:
    store = SqlCorpusStore.from_url(database_url)
    yield store
    await store.aclose()


def _plain(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


async def test_sql_store_matches_the_memory_store_and_resync_is_a_no_op(
    sql_store: SqlCorpusStore, tmp_path: Path
) -> None:
    first = await sync_synthetic(sql_store, tmp_path / "blobs")
    assert {i.outcome for i in first.items} <= {
        SyncOutcome.CREATED,
        SyncOutcome.REGISTERED_WITHOUT_FILE,
        SyncOutcome.UNCHANGED,  # another test in this session may have synced already
    }
    memory = InMemoryCorpusStore()
    await sync_synthetic(memory, tmp_path / "blobs")

    sql_rows = {r.id: r for r in await sql_store.list_versions()}
    mem_rows = {r.id: r for r in await memory.list_versions()}
    assert set(sql_rows) == set(mem_rows)
    for vid, mem in mem_rows.items():
        sql = sql_rows[vid]
        assert sql.metadata == mem.metadata
        assert sql.ingestion_state is mem.ingestion_state
        assert (sql.provision_count, sql.flagged_count, sql.anomaly_count) == (
            mem.provision_count,
            mem.flagged_count,
            mem.anomaly_count,
        )
        assert sql.unresolved_reference_count == mem.unresolved_reference_count
        assert sql.low_quality_pages == mem.low_quality_pages
        assert await sql_store.canonical_text(vid) == await memory.canonical_text(vid)
        assert list(await sql_store.pages(vid)) == list(await memory.pages(vid))
        assert list(await sql_store.provisions(vid)) == list(await memory.provisions(vid))
        assert list(await sql_store.definitions([vid])) == list(await memory.definitions([vid]))
        assert list(await sql_store.flagged_spans(vid)) == list(await memory.flagged_spans(vid))
        for p in await memory.provisions(vid):
            assert list(await sql_store.cross_references_from(p.id)) == list(
                await memory.cross_references_from(p.id)
            )
    assert list(await sql_store.list_instruments()) == list(await memory.list_instruments())
    assert await sql_store.definitions(list(sql_rows), term="BANK")

    before = await sql_store.list_versions()
    again = await sync_synthetic(sql_store, tmp_path / "blobs")
    assert {i.outcome for i in again.items} == {SyncOutcome.UNCHANGED}
    assert await sql_store.list_versions() == before


async def test_stored_regulatory_rows_cannot_be_changed_or_deleted(
    sql_store: SqlCorpusStore, database_url: str, tmp_path: Path
) -> None:
    await sync_synthetic(sql_store, tmp_path / "blobs")
    statements = [
        "UPDATE provisions SET text = 'tampered'",
        "DELETE FROM instrument_versions",
        "UPDATE version_metadata SET fingerprint = 'x'",
        "DELETE FROM ingestion_events",
        "TRUNCATE definitions CASCADE",
        "UPDATE instruments SET title = 'tampered'",
    ]
    with psycopg.connect(_plain(database_url), autocommit=True) as conn:
        for sql in statements:
            with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
                conn.execute(sql)
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(
                "INSERT INTO instruments (id, issuer, instrument_type, title, jurisdiction,"
                " topic_tags, created_at, visibility, tenant_id)"
                " VALUES ('x', 'x', 'act', 'x', 'GH', '{}', now(), 'tenant', 'tenant-a')"
            )


async def test_one_running_job_at_a_time_and_idempotent_starts(
    sql_store: SqlCorpusStore,
) -> None:
    key = f"key-{uuid.uuid4().hex}"
    job_id = f"job-{uuid.uuid4().hex}"
    started = await sql_store.start_job(job_id, "admin-1", key, AT)
    assert started.status is SyncStatus.RUNNING
    replay = await sql_store.start_job(f"job-{uuid.uuid4().hex}", "admin-1", key, AT)
    assert replay.id == job_id
    with pytest.raises(SyncAlreadyRunning) as exc:
        await sql_store.start_job(f"job-{uuid.uuid4().hex}", "admin-1", None, AT)
    assert exc.value.job_id == job_id

    assert await sql_store.fail_running_jobs(AT, "interrupted by a restart") == 1
    failed = await sql_store.get_job(job_id)
    assert failed is not None and failed.status is SyncStatus.FAILED
    assert failed.error == "interrupted by a restart"

    next_id = f"job-{uuid.uuid4().hex}"
    await sql_store.start_job(next_id, "admin-1", None, AT)
    await sql_store.finish_job(next_id, SyncStatus.SUCCEEDED, AT, None, None)
    done = await sql_store.get_job(next_id)
    assert done is not None and done.status is SyncStatus.SUCCEEDED and done.ended_at == AT


async def test_metadata_seq_orders_rows_store_wide(
    sql_store: SqlCorpusStore, tmp_path: Path
) -> None:
    """`current_versions` relies on a store-wide metadata order (M2 review B1): a row whose
    metadata was recorded last must sort after every other row, whatever its creation time."""
    await sync_synthetic(sql_store, tmp_path / "blobs")
    rows = await sql_store.list_versions()
    oldest = min(rows, key=lambda r: r.created_at)
    await sql_store.append_metadata(oldest.id, oldest.metadata, AT)
    after = {r.id: r for r in await sql_store.list_versions()}
    assert after[oldest.id].metadata_seq > max(
        r.metadata_seq for vid, r in after.items() if vid != oldest.id
    )
    assert after[oldest.id].metadata == oldest.metadata  # same content, re-recorded
