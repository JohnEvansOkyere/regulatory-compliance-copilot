"""Content-addressed, write-once storage for original documents (INV-14, INV-16).

The key *is* the SHA-256 of the bytes, so the same document is stored once and a stored
original can never be replaced with different bytes.
"""

from __future__ import annotations

from typing import Protocol


class BlobNotFound(KeyError):
    pass


class BlobIntegrityError(Exception):
    """Stored bytes no longer match their key (corruption or tampering)."""


class BlobStorage(Protocol):
    def put(self, data: bytes) -> str:
        """Store `data` if absent; return its key (lower-case hex SHA-256)."""
        ...

    def get(self, key: str) -> bytes:
        """Return the bytes for `key`, verified against the key. Raises BlobNotFound."""
        ...

    def exists(self, key: str) -> bool: ...

    def ready(self) -> bool:
        """The store can be reached. May raise instead of returning False."""
        ...
