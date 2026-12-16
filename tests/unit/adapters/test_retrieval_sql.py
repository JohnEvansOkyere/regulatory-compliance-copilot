"""M3-AT3 (SQL half): the tenant and scope filter is inside every generated query, in the WHERE
clause before ORDER BY/LIMIT (no post-filtering), and keyword queries can't inject operators."""

from __future__ import annotations

import re

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.sql import Select

from financial_docs_copilot.adapters.persistence.retrieval_index import (
    dense_statement,
    lexical_statement,
    reference_statement,
    tsquery_text,
    units_statement,
)
from financial_docs_copilot.domain.retrieval import UnitStrategy
from financial_docs_copilot.ports.retrieval import SearchScope

SCOPE = SearchScope(
    strategy=UnitStrategy.PROVISION_HEADER,
    tenant_id="tenant-a",
    version_ids=frozenset({"v-in-force"}),
    excluded_provision_ids=frozenset({"p-replaced"}),
    tenant_version_ids=frozenset({"pol-v1"}),
)


def _sql(stmt: Select[object]) -> str:
    compiled = stmt.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})
    return " ".join(str(compiled).split())


def _statements() -> dict[str, Select[object]]:
    lexical = lexical_statement("customer records", SCOPE, 10)
    assert lexical is not None
    return {
        "lexical": lexical,
        "dense": dense_statement([0.1] * 384, "model-x", SCOPE, 10),
        "reference": reference_statement(["s.3 > (2)"], SCOPE),
    }


@pytest.mark.parametrize("kind", ["lexical", "dense", "reference"])
def test_every_query_filters_tenant_and_scope_in_sql(kind: str) -> None:
    sql = _sql(_statements()[kind])
    where = sql.split(" WHERE ", 1)[1].split(" ORDER BY ", 1)[0]
    assert "retrieval_units.tenant_id = 'tenant-a'" in where
    assert "retrieval_units.tenant_id IS NULL" in where
    assert "retrieval_units.visibility = 'public'" in where
    assert "retrieval_units.visibility = 'tenant'" in where
    assert "'v-in-force'" in where and "'pol-v1'" in where
    assert "retrieval_units.strategy = 'provision_header'" in where
    assert "&&" in where and "'p-replaced'" in where  # excluded provisions
    assert "tenant-b" not in sql
    # Filter before ranking and limit: never a filter applied to an already-cut top-k.
    assert sql.index(" WHERE ") < sql.index(" ORDER BY ")
    if kind != "reference":
        assert sql.index(" ORDER BY ") < sql.index(" LIMIT ")
        assert sql.count("SELECT") == 1 + (1 if "EXISTS" in sql else 0)  # no outer re-filter


def test_tenant_units_need_the_callers_tenant_even_when_versions_match() -> None:
    sql = _sql(_statements()["lexical"])
    # The tenant branch ANDs tenant_id with the policy-version list.
    assert re.search(
        r"visibility = 'tenant' AND retrieval_units\.tenant_id = 'tenant-a' AND "
        r"retrieval_units\.version_id IN \('pol-v1'\)",
        sql,
    )


def test_by_id_read_filters_tenant_in_sql() -> None:
    """Security review M3: the by-ID read carries the tenant filter in its WHERE (INV-13)."""
    sql = _sql(units_statement(["u1", "u2"], "tenant-a"))
    where = sql[sql.index(" WHERE ") :]
    assert "retrieval_units.id IN ('u1', 'u2')" in where
    assert "retrieval_units.visibility = 'public' AND retrieval_units.tenant_id IS NULL" in where
    assert (
        "retrieval_units.visibility = 'tenant' AND retrieval_units.tenant_id = 'tenant-a'" in where
    )


def test_empty_version_scope_matches_nothing() -> None:
    empty = SearchScope(UnitStrategy.PROVISION, "tenant-a", frozenset())
    sql = _sql(dense_statement([0.0] * 384, "m", empty, 5))
    assert "false" in sql.lower()


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("customer records", "customer | records"),
        ("a & !b | c:* <-> d", "a | b | c | d"),
        ("records records", "records"),
        ("!!! &&", None),
        ("section 12(3)(b)", "section | 12 | 3 | b"),
    ],
)
def test_tsquery_is_built_from_plain_terms_only(query: str, expected: str | None) -> None:
    assert tsquery_text(query) == expected
