"""Integration fixtures: a fresh, migrated Postgres database per test session.

Uses DATABASE_URL from the environment (CI sets it), defaulting to the local compose database on
port 5433. The test database is created and dropped here, so the dev database is never touched.
"""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_URL = "postgresql+psycopg://postgres:postgres@localhost:5433/financial_docs"


def _admin_url(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    base = os.environ.get("DATABASE_URL", DEFAULT_URL)
    name = f"regcomply_test_{uuid.uuid4().hex[:8]}"
    head, _, _ = base.rpartition("/")
    try:
        admin = psycopg.connect(_admin_url(base), autocommit=True)
    except psycopg.OperationalError:
        if os.environ.get("CI"):
            raise  # in CI a missing database is a failure, not a skip
        pytest.skip("Postgres is not reachable: run `make up` first")
    with admin:
        admin.execute(f'CREATE DATABASE "{name}"')
    url = f"{head}/{name}"
    try:
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=REPO_ROOT,
            env={**os.environ, "DATABASE_URL": url},
            check=True,
            capture_output=True,
        )
        yield url
    finally:
        with psycopg.connect(_admin_url(base), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
