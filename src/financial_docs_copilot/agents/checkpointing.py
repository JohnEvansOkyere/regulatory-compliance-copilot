"""Checkpointer factory: in-memory for tests, Postgres for durable runs (INV-12, ADR-003).

It lives in `agents/` because LangGraph may only be imported here (M1-AT10). It opens the saver
from a connection string, so `agents/` never imports the psycopg driver itself.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from enum import Enum
from typing import Any, Literal, get_args

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from pydantic import BaseModel

from financial_docs_copilot.agents.nodes.gap_analysis import GapBranch
from financial_docs_copilot.agents.state import CaseState

CheckpointerKind = Literal["memory", "postgres"]
_PACKAGE = "financial_docs_copilot."


def _collect(annotation: Any, found: set[type]) -> None:
    if isinstance(annotation, type) and annotation.__module__.startswith(_PACKAGE):
        if annotation in found:
            return
        if issubclass(annotation, Enum):
            found.add(annotation)
            return
        if issubclass(annotation, BaseModel):
            found.add(annotation)
            for field in annotation.model_fields.values():
                _collect(field.annotation, found)
            return
    for arg in get_args(annotation):
        _collect(arg, found)


def checkpoint_types() -> list[tuple[str, str]]:
    """Every model and enum of ours that can appear in a checkpoint: `CaseState`, the `Send`
    payload, and everything they contain. Derived, so it can't drift from the schema."""
    found: set[type] = set()
    for root in (CaseState, GapBranch):
        _collect(root, found)
    return sorted((cls.__module__, cls.__qualname__) for cls in found)


def checkpoint_serializer() -> JsonPlusSerializer:
    """Strict: only our own state types (plus LangGraph's safe built-ins) are deserialized from a
    checkpoint. Anything else is refused instead of being constructed (defence in depth)."""
    return JsonPlusSerializer(allowed_msgpack_modules=checkpoint_types())


def libpq_url(sqlalchemy_url: str) -> str:
    """`postgresql+psycopg://...` (SQLAlchemy) -> `postgresql://...` (libpq/psycopg)."""
    scheme, sep, rest = sqlalchemy_url.partition("://")
    if not sep or not scheme.startswith("postgresql"):
        msg = "the checkpointer needs a postgresql:// URL"
        raise ValueError(msg)
    return f"postgresql://{rest}"


@asynccontextmanager
async def open_checkpointer(
    kind: CheckpointerKind, database_url: str | None = None
) -> AsyncIterator[BaseCheckpointSaver[Any]]:
    if kind == "memory":
        yield InMemorySaver(serde=checkpoint_serializer())
        return
    if database_url is None:
        msg = "a database URL is required for the postgres checkpointer"
        raise ValueError(msg)
    async with AsyncPostgresSaver.from_conn_string(
        libpq_url(database_url), serde=checkpoint_serializer()
    ) as saver:
        await saver.setup()  # LangGraph owns and migrates its checkpoint tables
        yield saver
