"""M0-AT6: 401 without a token, 403 for a low role, the right Principal otherwise (INV-13)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from financial_docs_copilot.core.config import AppEnv, Settings
from financial_docs_copilot.core.security import (
    DEV_TOKENS,
    Principal,
    Role,
    get_principal,
    require_role,
)
from financial_docs_copilot.main import create_app
from financial_docs_copilot.ports.identity import (
    IdentityProviderUnavailable,
    InvalidToken,
    NoAccessGranted,
)


def _add_routes(app: FastAPI) -> FastAPI:
    @app.get("/_test/officer-only")
    async def _officer(
        principal: Annotated[Principal, Depends(require_role(Role.COMPLIANCE_OFFICER))],
    ) -> dict[str, str]:
        return principal.model_dump(mode="json")

    @app.get("/_test/whoami")
    async def _whoami(
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, str]:
        return principal.model_dump(mode="json")

    return app


@pytest.fixture
def auth_client(app_factory: Callable[..., FastAPI]) -> TestClient:
    return TestClient(_add_routes(app_factory()), raise_server_exceptions=False)


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_m0_at6_missing_token_is_401(auth_client: TestClient) -> None:
    response = auth_client.get("/_test/officer-only")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthenticated"
    assert response.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize(
    "headers",
    [
        {"Authorization": "Bearer not-a-real-token"},
        {"Authorization": "Basic dXNlcjpwYXNz"},
        {"Authorization": "Bearer"},
    ],
)
def test_m0_at6_bad_credentials_are_401(auth_client: TestClient, headers: dict[str, str]) -> None:
    response = auth_client.get("/_test/whoami", headers=headers)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthenticated"


def test_m0_at6_insufficient_role_is_403(auth_client: TestClient) -> None:
    response = auth_client.get("/_test/officer-only", headers=_bearer("dev-tenant-a-analyst"))

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"


@pytest.mark.parametrize("role", ["compliance_officer", "admin"])
def test_m0_at6_sufficient_role_returns_principal(auth_client: TestClient, role: str) -> None:
    response = auth_client.get("/_test/officer-only", headers=_bearer(f"dev-tenant-b-{role}"))

    assert response.status_code == 200
    assert response.json() == {
        "tenant_id": "tenant-b",
        "user_id": f"tenant-b-{role}",
        "role": role,
    }


def test_dev_tokens_cover_both_tenants_and_all_roles() -> None:
    combos = {(p.tenant_id, p.role) for p in DEV_TOKENS.values()}

    assert combos == {(t, r) for t in ("tenant-a", "tenant-b") for r in Role}


def test_role_ordering() -> None:
    assert Role.VIEWER < Role.ANALYST < Role.COMPLIANCE_OFFICER < Role.ADMIN
    assert Role.ADMIN >= Role.COMPLIANCE_OFFICER
    assert not Role.ANALYST >= Role.COMPLIANCE_OFFICER
    assert sorted([Role.ADMIN, Role.VIEWER, Role.ANALYST]) == [
        Role.VIEWER,
        Role.ANALYST,
        Role.ADMIN,
    ]


OIDC = {
    "AUTH_MODE": "oidc",
    "OIDC_ISSUER": "https://login.examplia.invalid",
    "OIDC_AUDIENCE": "regcomply-api",
}


class FakeVerifier:
    """Accepts one token; otherwise raises what it was given."""

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error

    async def verify(self, token: str) -> Principal:
        if self.error is not None:
            raise self.error
        if token != "good":
            raise InvalidToken("malformed")
        return Principal(tenant_id="bank-a", user_id="user-1", role=Role.ANALYST)

    async def ready(self) -> bool:
        return self.error is None

    async def aclose(self) -> None:
        return None


@pytest.mark.parametrize(
    ("error", "token", "status", "code"),
    [
        (None, "dev-tenant-a-admin", 401, "unauthenticated"),
        (NoAccessGranted("no_role"), "good", 403, "forbidden"),
        (IdentityProviderUnavailable(), "good", 503, "dependency_unavailable"),
    ],
)
def test_oidc_failures_map_to_the_envelope(
    settings_factory: Callable[..., Settings],
    error: Exception | None,
    token: str,
    status: int,
    code: str,
) -> None:
    app = _add_routes(create_app(settings_factory(**OIDC), token_verifier=FakeVerifier(error)))
    response = TestClient(app).get("/_test/whoami", headers=_bearer(token))

    assert (response.status_code, response.json()["error"]["code"]) == (status, code)


def test_oidc_principal_reaches_role_checks(settings_factory: Callable[..., Settings]) -> None:
    app = _add_routes(create_app(settings_factory(**OIDC), token_verifier=FakeVerifier()))
    client = TestClient(app)

    assert client.get("/_test/whoami", headers=_bearer("good")).json()["tenant_id"] == "bank-a"
    assert client.get("/_test/officer-only", headers=_bearer("good")).status_code == 403


def test_oidc_mode_builds_a_verifier_and_dev_mode_does_not(
    settings_factory: Callable[..., Settings],
) -> None:
    assert create_app(settings_factory(**OIDC)).state.token_verifier is not None
    assert create_app(settings_factory()).state.token_verifier is None


def test_dev_tokens_refused_if_settings_bypass_validation(
    settings_factory: Callable[..., Settings],
) -> None:
    # Defence in depth: even if someone builds Settings without validation, demo refuses dev tokens.
    base = settings_factory()
    forged = Settings.model_construct(**{**base.__dict__, "app_env": AppEnv.DEMO})
    app = _add_routes(create_app(forged))
    client = TestClient(app, raise_server_exceptions=False)

    response = client.get("/_test/whoami", headers=_bearer("dev-tenant-a-admin"))

    assert response.status_code == 401
