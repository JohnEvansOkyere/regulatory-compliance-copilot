"""Typed application settings.

Every key in `.env.example` maps to exactly one field here, and the reverse is true too (M0-AT7).
Field names are the lower-case form of the environment variable names.
"""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Annotated, Self

from pydantic import Field, PositiveInt, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from starlette.requests import HTTPConnection


class AppEnv(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    DEMO = "demo"


class LogLevel(StrEnum):
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


class LogFormat(StrEnum):
    CONSOLE = "console"
    JSON = "json"


class StorageBackend(StrEnum):
    LOCAL = "local"
    S3 = "s3"


class AuthMode(StrEnum):
    DEV_TOKENS = "dev_tokens"
    OIDC = "oidc"


class LLMProvider(StrEnum):
    MOCK = "mock"
    EXTRACTIVE = "extractive"
    ANTHROPIC = "anthropic"
    OPENAI = "openai"
    OLLAMA = "ollama"


class EmbeddingProvider(StrEnum):
    MOCK = "mock"
    LOCAL = "local"
    OPENAI = "openai"


class RerankerProvider(StrEnum):
    NONE = "none"
    LOCAL_CROSS_ENCODER = "local_cross_encoder"


class ParserProvider(StrEnum):
    LOCAL = "local"
    DOCLING = "docling"


class VectorStore(StrEnum):
    PGVECTOR = "pgvector"


class CheckpointerKind(StrEnum):
    MEMORY = "memory"
    POSTGRES = "postgres"


# Environments where the static dev-token auth stub may be used.
DEV_TOKEN_ENVS: frozenset[AppEnv] = frozenset({AppEnv.DEVELOPMENT, AppEnv.TEST})


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        frozen=True,
    )

    # App
    app_env: AppEnv = AppEnv.DEVELOPMENT
    app_name: str = "regcomply-gh"
    log_level: LogLevel = LogLevel.INFO
    log_format: LogFormat = LogFormat.CONSOLE

    # Infrastructure. URLs may embed credentials, so they are secrets.
    database_url: SecretStr = SecretStr(
        "postgresql+psycopg://postgres:postgres@localhost:5433/financial_docs"
    )
    redis_url: SecretStr = SecretStr("redis://localhost:6379/0")
    storage_backend: StorageBackend = StorageBackend.LOCAL
    storage_root: Path = Path("./var/storage")
    # STORAGE_BACKEND=s3. Credentials come from the AWS environment (IAM role), never from here.
    s3_bucket: str = ""
    s3_region: str = ""  # empty = the AWS environment's default region

    # Auth
    auth_mode: AuthMode = AuthMode.DEV_TOKENS
    segregation_of_duties: bool = True
    # AUTH_MODE=oidc (ADR-024): the identity provider and the claims that carry tenant and role
    oidc_issuer: str = ""
    oidc_audience: str = ""
    oidc_tenant_claim: str = "tenant_id"
    oidc_role_claim: str = "role"

    # Providers (offline/mock by default, ADR-002)
    llm_provider: LLMProvider = LLMProvider.MOCK
    llm_model: str = ""
    llm_api_key: SecretStr = SecretStr("")
    embedding_provider: EmbeddingProvider = EmbeddingProvider.MOCK
    # Empty = the provider's default (local: BAAI/bge-small-en-v1.5; ADR-019).
    embedding_model: str = ""
    reranker_provider: RerankerProvider = RerankerProvider.NONE
    reranker_model: str = ""  # empty = cross-encoder/ms-marco-MiniLM-L-6-v2 (local)
    parser_provider: ParserProvider = ParserProvider.LOCAL
    vector_store: VectorStore = VectorStore.PGVECTOR

    # Agent runtime
    agent_config_path: Path = Path("./config/agents.yaml")
    # Runtime prompt files (prompts/README.md)
    prompts_path: Path = Path("./prompts")
    run_max_tokens: PositiveInt = 200_000
    run_max_seconds: PositiveInt = 900
    # memory | postgres: where checkpoints *and* run records (runs, steps, approvals, audit) live
    checkpointer: CheckpointerKind = CheckpointerKind.MEMORY
    # M1 stub tools read synthetic fixtures from here; real services replace them from M2.
    tool_fixtures_path: Path = Path("./tests/fixtures/m1")

    # Corpus. The agent tools read the ingested corpus: in Postgres when CHECKPOINTER=postgres,
    # otherwise in memory. Until the real manifest is verified (M2 slice 3) the default is the
    # synthetic regulator corpus, which the scripted demo and M1 placeholder data refer to.
    corpus_manifest_path: Path = Path("./tests/fixtures/synthetic_regulator/manifest.yaml")
    # Manifest `local_path`s are relative to this directory, and may not escape it.
    corpus_base_dir: Path = Path()
    corpus_config_path: Path = Path("./config/corpus.yaml")
    # Sync the manifest at startup when the corpus store holds no versions yet.
    corpus_sync_on_startup: bool = True
    source_fetch_enabled: bool = False

    # Retrieval (M3). Query-expansion glossary: reviewed configuration, never model output.
    glossary_path: Path = Path("./config/glossary.yaml")

    # Questions one person may ask per minute (counted per app process)
    ask_rate_per_minute: PositiveInt = 20

    # Uploads
    max_upload_mb: PositiveInt = 25
    allowed_upload_types: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "application/pdf",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "text/markdown",
        ]
    )

    @field_validator("allowed_upload_types", mode="before")
    @classmethod
    def _split_csv(cls, value: object) -> object:
        """Accept the comma-separated form used in `.env` files."""
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @model_validator(mode="after")
    def _dev_tokens_only_in_dev_or_test(self) -> Self:
        if self.auth_mode is AuthMode.DEV_TOKENS and self.app_env not in DEV_TOKEN_ENVS:
            allowed = ", ".join(sorted(DEV_TOKEN_ENVS))
            msg = f"AUTH_MODE=dev_tokens is only allowed when APP_ENV is one of: {allowed}"
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _segregation_of_duties_only_off_in_dev_or_test(self) -> Self:
        # INV-01/INV-11: whoever starts a run must not approve it, outside local work.
        if not self.segregation_of_duties and self.app_env not in DEV_TOKEN_ENVS:
            allowed = ", ".join(sorted(DEV_TOKEN_ENVS))
            msg = f"SEGREGATION_OF_DUTIES=false is only allowed when APP_ENV is one of: {allowed}"
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _selected_backends_are_configured(self) -> Self:
        if self.auth_mode is AuthMode.OIDC:
            if not self.oidc_issuer.startswith("https://"):
                msg = "AUTH_MODE=oidc needs OIDC_ISSUER to be an https:// URL"
                raise ValueError(msg)
            if not (self.oidc_audience and self.oidc_tenant_claim and self.oidc_role_claim):
                msg = "AUTH_MODE=oidc needs OIDC_AUDIENCE, OIDC_TENANT_CLAIM and OIDC_ROLE_CLAIM"
                raise ValueError(msg)
        if self.llm_provider is LLMProvider.ANTHROPIC and not self.llm_api_key.get_secret_value():
            msg = "LLM_PROVIDER=anthropic needs LLM_API_KEY"
            raise ValueError(msg)
        if self.storage_backend is StorageBackend.S3 and not self.s3_bucket:
            msg = "STORAGE_BACKEND=s3 needs S3_BUCKET"
            raise ValueError(msg)
        # Cloud storage means a shared deployment. Without this, forgetting APP_ENV there would
        # leave the practice logins (published in this repository) switched on (T12).
        if (
            self.storage_backend is StorageBackend.S3
            and self.auth_mode is AuthMode.DEV_TOKENS
            and self.app_env is not AppEnv.TEST
        ):
            msg = "STORAGE_BACKEND=s3 needs real login: set AUTH_MODE=oidc and APP_ENV"
            raise ValueError(msg)
        return self


def get_settings(conn: HTTPConnection) -> Settings:
    """FastAPI dependency: the Settings instance the app was created with."""
    settings: Settings = conn.app.state.settings
    return settings
