"""Shared fixtures.

M0 pitfall: tests must never read the developer's `.env`. Every Settings object here is built with
`_env_file=None`, and the autouse fixture below removes any configuration variables exported in
the shell so results don't depend on the machine running them.
"""

from __future__ import annotations

import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from financial_docs_copilot.core.config import Settings
from financial_docs_copilot.core.ids import SequentialIdGenerator
from financial_docs_copilot.main import create_app

REPO_ROOT = Path(__file__).resolve().parents[1]
ENV_EXAMPLE = REPO_ROOT / ".env.example"


def env_example_keys() -> list[str]:
    """Keys declared in .env.example (comments and blank lines ignored)."""
    keys: list[str] = []
    for raw in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        keys.append(line.split("=", 1)[0].strip())
    return keys


@pytest.fixture(autouse=True)
def _isolate_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in env_example_keys():
        monkeypatch.delenv(key, raising=False)


# Startup corpus syncs in tests write blobs here, never to the real storage root.
TEST_STORAGE_ROOT = tempfile.mkdtemp(prefix="regcomply-test-storage-")


def make_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "APP_ENV": "test",
        "LOG_FORMAT": "json",
        "STORAGE_ROOT": TEST_STORAGE_ROOT,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


@pytest.fixture
def settings_factory() -> Callable[..., Settings]:
    return make_settings


@pytest.fixture
def env_keys() -> list[str]:
    return env_example_keys()


@pytest.fixture
def env_example_path() -> Path:
    return ENV_EXAMPLE


@pytest.fixture
def settings() -> Settings:
    return make_settings()


@pytest.fixture
def app_factory() -> Callable[..., FastAPI]:
    def _factory(**overrides: Any) -> FastAPI:
        return create_app(make_settings(**overrides), id_generator=SequentialIdGenerator("cid"))

    return _factory


@pytest.fixture
def app(app_factory: Callable[..., FastAPI]) -> FastAPI:
    return app_factory()


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    # raise_server_exceptions=False so we can assert on the 500 envelope instead of the test
    # crashing: that's the behaviour a real client sees.
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client
