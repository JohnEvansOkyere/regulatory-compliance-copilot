"""The committed synthetic PDFs are exactly what the build script makes from the sources."""

from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
SCRIPT = ROOT / "scripts" / "build_synthetic_corpus.py"


def test_committed_pdfs_match_sources(tmp_path: Path) -> None:
    pytest.importorskip("reportlab")
    spec = importlib.util.spec_from_file_location("build_synthetic_corpus", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    sources = sorted(module.SOURCES.glob("*.md"))
    assert sources
    for source in sources:
        target = tmp_path / f"{source.stem}.pdf"
        module.render(source, target)
        committed = module.OUT / f"{source.stem}.pdf"
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        assert digest == hashlib.sha256(committed.read_bytes()).hexdigest(), (
            f"{committed.name} is stale: run `uv run python scripts/build_synthetic_corpus.py`"
        )
