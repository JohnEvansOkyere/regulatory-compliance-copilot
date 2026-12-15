"""Session fixture: the synthetic corpus, parsed once (see `_synthetic.py`)."""

from __future__ import annotations

import pytest

from ._synthetic import SyntheticCorpus, build_corpus


@pytest.fixture(scope="session")
def corpus() -> SyntheticCorpus:
    return build_corpus()


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
