"""The configuration a cloud deployment uses, together: OIDC login, S3 originals and Postgres,
with APP_ENV=demo (ADR-024). S3 and the identity provider are simulated; Postgres is real."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import boto3
import psycopg
import pytest
from fastapi.testclient import TestClient
from moto import mock_aws
from sqlalchemy.exc import ProgrammingError

from financial_docs_copilot.adapters.persistence.run_store import (
    REQUIRED_SCHEMA,
    SqlRunStore,
)
from financial_docs_copilot.core.config import Settings
from financial_docs_copilot.main import create_app
from unit.adapters.test_oidc import AUDIENCE, ISSUER, Provider, make, token

pytestmark = pytest.mark.integration

BUCKET = "examplia-originals"


@pytest.fixture
def bucket(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        monkeypatch.setenv(name, "testing")  # never a real AWS account
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket=BUCKET)
        yield client


def _settings(database_url: str) -> Settings:
    return Settings(
        _env_file=None,
        APP_ENV="demo",
        LOG_FORMAT="json",
        AUTH_MODE="oidc",
        OIDC_ISSUER=ISSUER,
        OIDC_AUDIENCE=AUDIENCE,
        STORAGE_BACKEND="s3",
        S3_BUCKET=BUCKET,
        S3_REGION="us-east-1",
        CHECKPOINTER="postgres",
        DATABASE_URL=database_url,
    )


def _get(client: TestClient, path: str, bearer: str) -> Any:
    return client.get(path, headers={"Authorization": f"Bearer {bearer}"})


def test_cloud_configuration_starts_serves_and_reports_readiness(
    bucket: Any, database_url: str
) -> None:
    provider = Provider()
    app = create_app(_settings(database_url), token_verifier=make(provider))
    with TestClient(app, raise_server_exceptions=False) as client:
        ready = client.get("/health/ready")
        assert ready.json()["checks"] == {"storage": "ok", "database": "ok", "login": "ok"}

        # The startup sync put every original into the bucket, under its own hash.
        stored = [o["Key"] for o in bucket.list_objects_v2(Bucket=BUCKET)["Contents"]]
        assert len(stored) == 7 and all(name.startswith("sha256/") for name in stored)

        assert _get(client, "/api/v1/instruments", token()).status_code == 200
        assert _get(client, "/api/v1/instruments", "dev-tenant-a-admin").status_code == 401
        assert _get(client, "/api/v1/instruments", token(role="none")).status_code == 403

        app.state.readiness.cache_seconds = 0  # look again now, not in five seconds
        bucket.delete_objects(Bucket=BUCKET, Delete={"Objects": [{"Key": k} for k in stored]})
        bucket.delete_bucket(Bucket=BUCKET)
        broken = client.get("/health/ready")
        assert broken.status_code == 503
        assert broken.json()["error"]["details"]["checks"]["storage"] == "fail"
        assert client.get("/health").status_code == 200  # alive, just not ready


async def _database_ready(url: str) -> bool:
    store = SqlRunStore.from_url(url)
    try:
        return await store.ready()
    finally:
        await store.aclose()


def test_only_an_up_to_date_database_is_ready(database_url: str) -> None:
    assert asyncio.run(_database_ready(database_url))
    head, _, _ = database_url.rpartition("/")
    with pytest.raises(ProgrammingError, match="alembic_version"):  # never migrated
        asyncio.run(_database_ready(f"{head}/postgres"))

    libpq = database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    with psycopg.connect(libpq, autocommit=True) as conn:
        conn.execute("UPDATE alembic_version SET version_num = '0001'")
        try:
            assert not asyncio.run(_database_ready(database_url))  # migrated, but outdated
        finally:
            conn.execute("UPDATE alembic_version SET version_num = %s", (REQUIRED_SCHEMA,))
