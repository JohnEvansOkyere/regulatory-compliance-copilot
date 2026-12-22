"""Local filesystem `BlobStorage`: `<root>/sha256/<ab>/<full hash>`, written once (INV-14).

Writes go to a temporary file in the same directory, then are renamed into place, so a crash
never leaves a partial original under its final name. Existing blobs are never rewritten, and
reads re-hash the bytes so corruption is detected rather than served.
"""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path

from financial_docs_copilot.ports.blob_storage import BlobIntegrityError, BlobNotFound

_KEY = re.compile(r"[0-9a-f]{64}")


class LocalBlobStorage:
    def __init__(self, root: Path) -> None:
        self._root = root

    def _path(self, key: str) -> Path:
        if not _KEY.fullmatch(key):
            raise BlobNotFound(key)
        return self._root / "sha256" / key[:2] / key

    def put(self, data: bytes) -> str:
        key = hashlib.sha256(data).hexdigest()
        target = self._path(key)
        if target.exists():
            return key
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".incoming-")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            Path(tmp).chmod(0o444)
            Path(tmp).replace(target)
        finally:
            Path(tmp).unlink(missing_ok=True)
        return key

    def get(self, key: str) -> bytes:
        path = self._path(key)
        try:
            data = path.read_bytes()
        except FileNotFoundError as exc:
            raise BlobNotFound(key) from exc
        if hashlib.sha256(data).hexdigest() != key:
            msg = f"stored blob {key[:12]}… does not match its hash"
            raise BlobIntegrityError(msg)
        return data

    def exists(self, key: str) -> bool:
        try:
            return self._path(key).is_file()
        except BlobNotFound:
            return False

    def ready(self) -> bool:
        self._root.mkdir(parents=True, exist_ok=True)
        return os.access(self._root, os.R_OK | os.W_OK)
