"""Content-addressed, write-once blob storage (INV-14)."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

from financial_docs_copilot.adapters.storage.local_blob import LocalBlobStorage
from financial_docs_copilot.ports.blob_storage import BlobIntegrityError, BlobNotFound


def test_put_returns_the_hash_and_get_returns_the_bytes(tmp_path: Path) -> None:
    storage = LocalBlobStorage(tmp_path)
    key = storage.put(b"original")
    assert key == hashlib.sha256(b"original").hexdigest()
    assert storage.get(key) == b"original" and storage.exists(key)
    assert storage.put(b"original") == key  # idempotent
    assert [p.name for p in tmp_path.rglob("*") if p.is_file()] == [key]


def test_stored_files_are_read_only(tmp_path: Path) -> None:
    key = LocalBlobStorage(tmp_path).put(b"original")
    path = next(p for p in tmp_path.rglob(key))
    assert not os.access(path, os.W_OK) or os.geteuid() == 0


def test_corruption_is_detected_not_served(tmp_path: Path) -> None:
    storage = LocalBlobStorage(tmp_path)
    key = storage.put(b"original")
    path = next(p for p in tmp_path.rglob(key))
    path.chmod(0o644)
    path.write_bytes(b"tampered")
    with pytest.raises(BlobIntegrityError):
        storage.get(key)


@pytest.mark.parametrize("key", ["0" * 64, "../../etc/passwd", "ABC", ""])
def test_unknown_or_malformed_keys_are_not_found(tmp_path: Path, key: str) -> None:
    storage = LocalBlobStorage(tmp_path)
    with pytest.raises(BlobNotFound):
        storage.get(key)
    assert storage.exists(key) is False
