"""S3 blob storage behaves like the local one: content-addressed, write-once, checked on read
(INV-14, INV-16). Offline: moto simulates S3."""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from typing import Any

import boto3
import pytest
from botocore.exceptions import ClientError
from moto import mock_aws

from financial_docs_copilot.adapters.storage import s3_blob
from financial_docs_copilot.adapters.storage.s3_blob import S3BlobStorage
from financial_docs_copilot.ports.blob_storage import BlobIntegrityError, BlobNotFound

BUCKET = "examplia-originals"


@pytest.fixture
def s3(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    # Never let a test reach a real AWS account, whatever this machine has configured.
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        monkeypatch.setenv(name, "testing")
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket=BUCKET)
        yield client


def test_round_trip_and_idempotent_put(s3: Any) -> None:
    storage = S3BlobStorage.connect(BUCKET, "us-east-1")
    key = storage.put(b"original")
    assert key == hashlib.sha256(b"original").hexdigest()
    assert storage.get(key) == b"original" and storage.exists(key) and storage.ready()
    assert storage.put(b"original") == key
    names = [o["Key"] for o in s3.list_objects_v2(Bucket=BUCKET)["Contents"]]
    assert names == [f"sha256/{key[:2]}/{key}"]


def test_racing_writer_never_replaces_the_first(s3: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    storage = S3BlobStorage(BUCKET, s3)
    key = hashlib.sha256(b"original").hexdigest()
    s3.put_object(Bucket=BUCKET, Key=f"sha256/{key[:2]}/{key}", Body=b"stored first")
    # Both workers looked before either wrote, so this one still believes the object is absent.
    monkeypatch.setattr(storage, "exists", lambda _key: False)
    assert storage.put(b"original") == key
    stored = s3.get_object(Bucket=BUCKET, Key=f"sha256/{key[:2]}/{key}")["Body"].read()
    assert stored == b"stored first"


def test_corruption_is_detected_not_served(s3: Any) -> None:
    storage = S3BlobStorage(BUCKET, s3)
    key = storage.put(b"original")
    s3.put_object(Bucket=BUCKET, Key=f"sha256/{key[:2]}/{key}", Body=b"tampered")
    with pytest.raises(BlobIntegrityError):
        storage.get(key)


@pytest.mark.parametrize("key", ["0" * 64, "../../etc/passwd", "ABC", ""])
def test_unknown_or_malformed_keys_are_not_found(s3: Any, key: str) -> None:
    storage = S3BlobStorage(BUCKET, s3)
    with pytest.raises(BlobNotFound):
        storage.get(key)
    assert storage.exists(key) is False


def test_access_denied_is_an_error_not_a_missing_file() -> None:
    class Denied:
        def _refuse(self, **_: Any) -> None:
            raise ClientError({"Error": {"Code": "403", "Message": "Forbidden"}}, "HeadObject")

        head_object = get_object = head_bucket = _refuse

    storage = S3BlobStorage(BUCKET, Denied())  # type: ignore[arg-type]
    for call in (storage.exists, storage.get):
        with pytest.raises(ClientError):
            call("0" * 64)
    with pytest.raises(ClientError):
        storage.ready()


class _Conflicting:
    """S3 answering 409 while another upload of the same object is in progress."""

    def __init__(self, *codes: str) -> None:
        self.codes = list(codes)
        self.conditions: list[str] = []

    def head_object(self, **_: Any) -> None:
        raise ClientError({"Error": {"Code": "404", "Message": ""}}, "HeadObject")

    def put_object(self, **request: Any) -> None:
        self.conditions.append(request["IfNoneMatch"])
        if self.codes:
            raise ClientError({"Error": {"Code": self.codes.pop(0), "Message": ""}}, "PutObject")


@pytest.mark.parametrize("then", [(), ("PreconditionFailed",)])
def test_simultaneous_upload_is_retried_and_stays_conditional(
    monkeypatch: pytest.MonkeyPatch, then: tuple[str, ...]
) -> None:
    monkeypatch.setattr(s3_blob, "RETRY_SECONDS", 0)
    client = _Conflicting("ConditionalRequestConflict", *then)
    key = S3BlobStorage(BUCKET, client).put(b"original")  # type: ignore[arg-type]
    assert key == hashlib.sha256(b"original").hexdigest()
    assert client.conditions == ["*", "*"]


def test_endless_conflict_is_an_error_not_a_silent_success(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(s3_blob, "RETRY_SECONDS", 0)
    client = _Conflicting(*["ConditionalRequestConflict"] * 10)
    with pytest.raises(ClientError):
        S3BlobStorage(BUCKET, client).put(b"original")  # type: ignore[arg-type]
    assert len(client.conditions) == s3_blob.PUT_ATTEMPTS
