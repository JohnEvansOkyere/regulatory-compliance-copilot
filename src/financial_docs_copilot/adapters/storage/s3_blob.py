"""Amazon S3 `BlobStorage` (ADR-024): objects at `sha256/<ab>/<full hash>`, written once (INV-14).

The first write wins: every upload carries `If-None-Match: *`, so S3 itself refuses to replace an
existing object, even when two workers upload at the same moment. S3 also checks the SHA-256 of
what it receives, and reads re-hash the bytes. The bucket's own settings (versioning, encryption,
no public access) are part of the deployment, not of this class.

Credentials come from the standard AWS chain (in AWS, the task's IAM role), never from Settings.
The role needs `s3:ListBucket`: without it S3 answers 403 for a missing object, which is raised
as an error here rather than being mistaken for "not found".
"""

from __future__ import annotations

import base64
import hashlib
import re
import time
from typing import TYPE_CHECKING

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from financial_docs_copilot.ports.blob_storage import BlobIntegrityError, BlobNotFound

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

_KEY = re.compile(r"[0-9a-f]{64}")
PUT_ATTEMPTS = 4
RETRY_SECONDS = 0.25
_MISSING = frozenset({"404", "NoSuchKey", "NotFound"})


def _code(exc: ClientError) -> str:
    return str(exc.response.get("Error", {}).get("Code", ""))


class S3BlobStorage:
    def __init__(self, bucket: str, client: S3Client, probe: S3Client | None = None) -> None:
        self._bucket = bucket
        self._s3 = client
        self._probe = probe or client

    @classmethod
    def connect(cls, bucket: str, region: str | None = None) -> S3BlobStorage:
        config = Config(
            connect_timeout=5, read_timeout=30, retries={"mode": "standard", "max_attempts": 3}
        )
        # Readiness must answer quickly and never hold a worker thread for long.
        quick = Config(connect_timeout=1, read_timeout=2, retries={"total_max_attempts": 1})
        return cls(
            bucket,
            boto3.client("s3", region_name=region or None, config=config),
            boto3.client("s3", region_name=region or None, config=quick),
        )

    @staticmethod
    def _name(key: str) -> str:
        if not _KEY.fullmatch(key):
            raise BlobNotFound(key)
        return f"sha256/{key[:2]}/{key}"

    def put(self, data: bytes) -> str:
        digest = hashlib.sha256(data)
        key = digest.hexdigest()
        if self.exists(key):  # skip a needless upload; the condition below is the guarantee
            return key
        for attempt in range(1, PUT_ATTEMPTS + 1):
            try:
                self._s3.put_object(
                    Bucket=self._bucket,
                    Key=self._name(key),
                    Body=data,
                    ChecksumSHA256=base64.b64encode(digest.digest()).decode(),
                    IfNoneMatch="*",
                )
            except ClientError as exc:
                if _code(exc) == "PreconditionFailed":  # already stored by someone else
                    return key
                # Another upload of the same object is in progress: S3 says to try again.
                if _code(exc) != "ConditionalRequestConflict" or attempt == PUT_ATTEMPTS:
                    raise
                time.sleep(RETRY_SECONDS * attempt)
            else:
                return key
        return key

    def get(self, key: str) -> bytes:
        try:
            data = self._s3.get_object(Bucket=self._bucket, Key=self._name(key))["Body"].read()
        except ClientError as exc:
            if _code(exc) in _MISSING:
                raise BlobNotFound(key) from exc
            raise
        if hashlib.sha256(data).hexdigest() != key:
            msg = f"stored blob {key[:12]}… does not match its hash"
            raise BlobIntegrityError(msg)
        return data

    def exists(self, key: str) -> bool:
        try:
            self._s3.head_object(Bucket=self._bucket, Key=self._name(key))
        except BlobNotFound:
            return False
        except ClientError as exc:
            if _code(exc) in _MISSING:
                return False
            raise
        return True

    def ready(self) -> bool:
        """The bucket exists and this role may list it. Doesn't prove read or write access."""
        self._probe.head_bucket(Bucket=self._bucket)
        return True
