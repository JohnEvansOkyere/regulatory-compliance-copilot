"""`RetrievalIndex` and `RetrievalTraceStore` on Postgres (Alembic `0004`).

Keyword search uses the generated `tsv` column ('english' configuration, so words are
stemmed) ranked by `ts_rank_cd`; vector search uses pgvector cosine distance over the HNSW
index. **Every query carries the same scope predicate (`scope_predicate`) in its WHERE clause,
before ORDER BY/LIMIT** (INV-13; M3-AT3 checks the compiled SQL). Vector search turns on
pgvector's iterative index scan, so a selective filter still fills `k` results instead of
silently returning fewer.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import (
    ColumnElement,
    Select,
    Text,
    and_,
    cast,
    func,
    literal,
    literal_column,
    not_,
    or_,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, array, insert
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from financial_docs_copilot.adapters.persistence.tables import (
    EMBEDDING_DIM,
    retrieval_traces,
    retrieval_unit_vectors,
    retrieval_units,
)
from financial_docs_copilot.domain.retrieval import (
    RetrievalTrace,
    RetrievalUnit,
    UnitStrategy,
    Visibility,
)
from financial_docs_copilot.ports.retrieval import ScoredUnit, SearchScope
from financial_docs_copilot.services.retrieval.tokens import terms

U = retrieval_units.c
V = retrieval_unit_vectors.c


def visible_to(tenant_id: str) -> ColumnElement[bool]:
    """Public units, or the caller's own tenant units (INV-13): the by-ID read's filter."""
    return or_(
        and_(U.visibility == Visibility.PUBLIC.value, U.tenant_id.is_(None)),
        and_(U.visibility == Visibility.TENANT.value, U.tenant_id == tenant_id),
    )


def units_statement(unit_ids: Sequence[str], tenant_id: str) -> Select[Any]:
    return select(retrieval_units).where(U.id.in_(list(unit_ids)), visible_to(tenant_id))


def scope_predicate(scope: SearchScope) -> ColumnElement[bool]:
    """The in-query scope filter: strategy, no excluded provision, and either a public unit of
    an in-force version or one of the caller's own tenant units of an allowed version."""

    def versions(ids: frozenset[str]) -> ColumnElement[bool]:
        return U.version_id.in_(sorted(ids)) if ids else literal(False)

    conditions: list[ColumnElement[bool]] = [
        U.strategy == scope.strategy.value,
        or_(
            and_(
                U.visibility == Visibility.PUBLIC.value,
                U.tenant_id.is_(None),
                versions(scope.version_ids),
            ),
            and_(
                U.visibility == Visibility.TENANT.value,
                U.tenant_id == scope.tenant_id,
                versions(scope.tenant_version_ids),
            ),
        ),
    ]
    if scope.excluded_provision_ids:
        conditions.append(
            not_(
                U.provision_ids.overlap(
                    cast(array(sorted(scope.excluded_provision_ids)), ARRAY(Text))
                )
            )
        )
    return and_(*conditions)


def tsquery_text(query: str) -> str | None:
    """OR of the query's terms ('records | kept'). Terms are [a-z0-9]+ only, so the string is
    always valid `to_tsquery` syntax and can't carry operators from the user."""
    words = list(dict.fromkeys(terms(query)))
    return " | ".join(words) if words else None


def lexical_statement(query: str, scope: SearchScope, k: int) -> Select[Any] | None:
    q_text = tsquery_text(query)
    if q_text is None:
        return None
    # The configuration is a constant (never user input), written into the SQL as a literal.
    tsq = func.to_tsquery(literal_column("'english'::regconfig"), q_text)
    rank = func.ts_rank_cd(U.tsv, tsq)
    return (
        select(U.id, rank.label("score"))
        .where(scope_predicate(scope), U.tsv.op("@@")(tsq))
        .order_by(rank.desc(), U.id)
        .limit(k)
    )


def dense_statement(
    vector: Sequence[float], embedding_model: str, scope: SearchScope, k: int
) -> Select[Any]:
    distance = V.embedding.cosine_distance(list(vector))
    return (
        select(U.id, (1 - distance).label("score"))
        .select_from(retrieval_unit_vectors.join(retrieval_units, V.unit_id == U.id))
        .where(scope_predicate(scope), V.model == embedding_model)
        .order_by(distance, U.id)
        .limit(k)
    )


def reference_statement(targets: Sequence[str], scope: SearchScope) -> Select[Any]:
    matches = or_(
        *(
            or_(
                U.ref_path == t,
                U.ref_path.startswith(f"{t} > ", autoescape=True),
                U.ref_path.startswith(f"{t}(", autoescape=True),
            )
            for t in targets
        )
    )
    return (
        select(retrieval_units)
        .where(scope_predicate(scope), matches)
        .order_by(U.version_id, U.char_start, U.part)
    )


def _unit(row: Any) -> RetrievalUnit:
    return RetrievalUnit(
        id=row.id,
        strategy=row.strategy,
        visibility=row.visibility,
        tenant_id=row.tenant_id,
        instrument_id=row.instrument_id,
        version_id=row.version_id,
        provision_id=row.provision_id,
        provision_ids=tuple(row.provision_ids),
        path=row.path,
        ref_path=row.ref_path,
        page=row.page,
        char_start=row.char_start,
        char_end=row.char_end,
        part=row.part,
        text=row.text,
        header=row.header,
        content_hash=row.content_hash,
    )


class SqlRetrievalIndex:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    @classmethod
    def from_url(cls, url: str) -> SqlRetrievalIndex:
        return cls(create_async_engine(url, pool_pre_ping=True))

    @property
    def engine(self) -> AsyncEngine:
        return self._engine

    async def aclose(self) -> None:
        await self._engine.dispose()

    async def indexed_versions(
        self, strategy: UnitStrategy, embedding_model: str | None
    ) -> frozenset[str]:
        stmt = select(U.version_id).distinct().where(U.strategy == strategy.value)
        if embedding_model is not None:
            stmt = stmt.where(
                select(V.unit_id).where(V.unit_id == U.id, V.model == embedding_model).exists()
            )
        async with self._engine.connect() as conn:
            return frozenset((await conn.scalars(stmt)).all())

    async def add(
        self,
        units: Sequence[RetrievalUnit],
        vectors: Sequence[Sequence[float]] | None,
        embedding_model: str | None,
    ) -> None:
        if not units:
            return
        if vectors is not None:
            if embedding_model is None or len(vectors) != len(units):
                msg = "vectors need an embedding model and one vector per unit"
                raise ValueError(msg)
            if any(len(v) != EMBEDDING_DIM for v in vectors):
                msg = f"the Postgres index stores {EMBEDDING_DIM}-dimensional vectors"
                raise ValueError(msg)
        async with self._engine.begin() as conn:
            await conn.execute(
                insert(retrieval_units)
                .values(
                    [
                        {
                            **u.model_dump(
                                mode="json", exclude={"strategy", "visibility", "provision_ids"}
                            ),
                            "strategy": u.strategy.value,
                            "visibility": u.visibility.value,
                            "provision_ids": list(u.provision_ids),
                            "created_at": func.now(),
                        }
                        for u in units
                    ]
                )
                .on_conflict_do_nothing(index_elements=["id"])
            )
            if vectors is not None and embedding_model is not None:
                await conn.execute(
                    insert(retrieval_unit_vectors)
                    .values(
                        [
                            {
                                "unit_id": u.id,
                                "model": embedding_model,
                                "embedding": list(v),
                                "created_at": func.now(),
                            }
                            for u, v in zip(units, vectors, strict=True)
                        ]
                    )
                    .on_conflict_do_nothing(index_elements=["unit_id", "model"])
                )

    async def lexical(self, query: str, scope: SearchScope, k: int) -> Sequence[ScoredUnit]:
        stmt = lexical_statement(query, scope, k)
        if stmt is None:
            return []
        async with self._engine.connect() as conn:
            rows = (await conn.execute(stmt)).all()
        return [ScoredUnit(r.id, float(r.score)) for r in rows]

    async def dense(
        self, vector: Sequence[float], embedding_model: str, scope: SearchScope, k: int
    ) -> Sequence[ScoredUnit]:
        async with self._engine.begin() as conn:
            # Keep scanning the HNSW graph until k rows pass the filter (pgvector >= 0.8).
            await conn.execute(text("SET LOCAL hnsw.iterative_scan = strict_order"))
            await conn.execute(text("SET LOCAL hnsw.ef_search = 100"))
            rows = (await conn.execute(dense_statement(vector, embedding_model, scope, k))).all()
        return [ScoredUnit(r.id, float(r.score)) for r in rows]

    async def units(self, unit_ids: Sequence[str], tenant_id: str) -> Sequence[RetrievalUnit]:
        if not unit_ids:
            return []
        async with self._engine.connect() as conn:
            rows = (await conn.execute(units_statement(unit_ids, tenant_id))).all()
        return [_unit(r) for r in rows]

    async def by_reference(
        self, targets: Sequence[str], scope: SearchScope
    ) -> Sequence[RetrievalUnit]:
        if not targets:
            return []
        async with self._engine.connect() as conn:
            rows = (await conn.execute(reference_statement(targets, scope))).all()
        return [_unit(r) for r in rows]


class SqlRetrievalTraceStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def save(self, trace: RetrievalTrace) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                insert(retrieval_traces).values(
                    trace_id=trace.trace_id,
                    tenant_id=trace.tenant_id,
                    trace=trace.model_dump(mode="json"),
                    created_at=func.now(),
                )
            )

    async def get(self, trace_id: str, tenant_id: str) -> RetrievalTrace | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    select(retrieval_traces.c.trace).where(
                        retrieval_traces.c.trace_id == trace_id,
                        retrieval_traces.c.tenant_id == tenant_id,
                    )
                )
            ).first()
        return None if row is None else RetrievalTrace.model_validate(row.trace)
