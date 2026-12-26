"""M0-AT5 (dev tokens refused outside dev/test) and M0-AT7 (.env.example <-> Settings parity)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError

from financial_docs_copilot.core.config import AppEnv, AuthMode, LLMProvider, Settings


def test_m0_at5_dev_tokens_refused_in_demo() -> None:
    with pytest.raises(ValidationError, match="dev_tokens"):
        Settings(_env_file=None, APP_ENV="demo", AUTH_MODE="dev_tokens")


@pytest.mark.parametrize("env", ["development", "test"])
def test_dev_tokens_allowed_in_dev_and_test(env: str) -> None:
    settings = Settings(_env_file=None, APP_ENV=env, AUTH_MODE="dev_tokens")

    assert settings.auth_mode is AuthMode.DEV_TOKENS


def test_demo_with_oidc_is_valid() -> None:
    settings = Settings(
        _env_file=None,
        APP_ENV="demo",
        AUTH_MODE="oidc",
        OIDC_ISSUER="https://login.examplia.invalid",
        OIDC_AUDIENCE="regcomply-api",
    )

    assert settings.app_env is AppEnv.DEMO


@pytest.mark.parametrize(
    ("values", "names"),
    [
        ({"AUTH_MODE": "oidc", "OIDC_AUDIENCE": "a"}, "OIDC_ISSUER"),
        ({"AUTH_MODE": "oidc", "OIDC_AUDIENCE": "a", "OIDC_ISSUER": "http://x"}, "OIDC_ISSUER"),
        ({"AUTH_MODE": "oidc", "OIDC_ISSUER": "https://x"}, "OIDC_AUDIENCE"),
        ({"STORAGE_BACKEND": "s3"}, "S3_BUCKET"),
        # APP_ENV forgotten in the cloud must not leave the practice logins on
        ({"STORAGE_BACKEND": "s3", "S3_BUCKET": "b"}, "AUTH_MODE=oidc"),
    ],
)
def test_half_configured_backends_are_refused(values: dict[str, str], names: str) -> None:
    with pytest.raises(ValidationError, match=names):
        Settings(_env_file=None, **values)


def test_m0_at7_every_env_example_key_is_a_settings_field(env_keys: list[str]) -> None:
    fields = set(Settings.model_fields)
    missing = [key for key in env_keys if key.lower() not in fields]

    assert missing == []


def test_m0_at7_every_settings_field_is_documented_in_env_example(env_keys: list[str]) -> None:
    documented = {key.lower() for key in env_keys}
    undocumented = sorted(set(Settings.model_fields) - documented)

    assert undocumented == []


def test_m0_at7_env_example_values_parse(env_example_path: Path) -> None:
    settings = Settings(_env_file=env_example_path)

    assert settings.app_env is AppEnv.DEVELOPMENT
    assert settings.llm_provider is LLMProvider.MOCK
    assert settings.allowed_upload_types == [
        "application/pdf",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "text/markdown",
    ]
    assert settings.source_fetch_enabled is False
    assert settings.run_max_tokens == 200000


def test_secrets_are_not_shown_in_repr(settings_factory: Callable[..., Settings]) -> None:
    settings = settings_factory(
        LLM_API_KEY="sk-very-secret",
        DATABASE_URL="postgresql+psycopg://u:dbpass@h/db",
    )

    assert isinstance(settings.llm_api_key, SecretStr)
    assert "sk-very-secret" not in repr(settings)
    assert "dbpass" not in repr(settings)
    assert settings.llm_api_key.get_secret_value() == "sk-very-secret"


def test_invalid_provider_rejected(settings_factory: Callable[..., Settings]) -> None:
    with pytest.raises(ValidationError):
        settings_factory(LLM_PROVIDER="some-random-vendor")


def test_segregation_of_duties_cannot_be_disabled_outside_dev_or_test() -> None:
    with pytest.raises(ValidationError, match="SEGREGATION_OF_DUTIES"):
        Settings(_env_file=None, APP_ENV="demo", AUTH_MODE="oidc", SEGREGATION_OF_DUTIES=False)  # type: ignore[call-arg]
    relaxed = Settings(_env_file=None, APP_ENV="test", SEGREGATION_OF_DUTIES=False)  # type: ignore[call-arg]
    assert relaxed.segregation_of_duties is False
