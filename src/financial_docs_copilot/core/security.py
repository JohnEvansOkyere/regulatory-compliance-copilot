"""Caller identity and the tenant seam (INV-13, M0-AT6).

Every later endpoint and agent tool gets a `Principal` and scopes data access by its `tenant_id`.
Two modes:
- `dev_tokens`: static bearer tokens for fixture tenants. Only in development/test; the Settings
  validator enforces that, and `get_principal` checks again in case validation was bypassed.
- `oidc`: access tokens from an OpenID Connect provider, checked by the app's `TokenVerifier`
  (ADR-024). A dev token is never accepted in this mode.
"""

from __future__ import annotations

import hmac
from collections.abc import Awaitable, Callable
from typing import Annotated

import structlog
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from financial_docs_copilot.core.config import DEV_TOKEN_ENVS, AuthMode, Settings, get_settings
from financial_docs_copilot.core.errors import (
    DependencyUnavailable,
    Forbidden,
    Unauthenticated,
)
from financial_docs_copilot.domain.access import Principal, Role
from financial_docs_copilot.ports.identity import (
    IdentityProviderUnavailable,
    InvalidToken,
    NoAccessGranted,
    TokenVerifier,
)

log = structlog.get_logger(__name__)


FIXTURE_TENANTS: tuple[str, ...] = ("tenant-a", "tenant-b")

# token -> principal, e.g. "dev-tenant-a-analyst". Dev/test only; never valid in other envs.
DEV_TOKENS: dict[str, Principal] = {
    f"dev-{tenant}-{role.value}": Principal(
        tenant_id=tenant, user_id=f"{tenant}-{role.value}", role=role
    )
    for tenant in FIXTURE_TENANTS
    for role in Role
}

_bearer = HTTPBearer(auto_error=False, description="Bearer access token")


def _lookup_dev_token(token: str) -> Principal | None:
    found: Principal | None = None
    # Compare against every token in constant time rather than a dict lookup.
    for candidate, principal in DEV_TOKENS.items():
        if hmac.compare_digest(candidate.encode(), token.encode()):
            found = principal
    return found


async def _verify_oidc(verifier: TokenVerifier | None, token: str) -> Principal:
    if verifier is None:  # misconfigured app: nobody gets in
        log.error("oidc_verifier_missing")
        raise DependencyUnavailable()
    try:
        return await verifier.verify(token)
    except InvalidToken as exc:
        log.info("authn_failed", reason=exc.reason)
        raise Unauthenticated() from None
    except NoAccessGranted as exc:
        log.info("authz_denied", reason=exc.reason)
        raise Forbidden() from None
    except IdentityProviderUnavailable:
        raise DependencyUnavailable() from None


async def get_principal(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Principal:
    """Resolve the caller. Fails closed: no credentials or unknown credentials give 401."""
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise Unauthenticated()

    if settings.auth_mode is AuthMode.OIDC:
        return await _verify_oidc(request.app.state.token_verifier, credentials.credentials)

    if settings.app_env not in DEV_TOKEN_ENVS:
        log.error("dev_tokens_refused", app_env=settings.app_env.value)
        raise Unauthenticated()

    principal = _lookup_dev_token(credentials.credentials)
    if principal is None:
        log.info("authn_failed", reason="unknown_token")
        raise Unauthenticated()
    return principal


def require_role(min_role: Role) -> Callable[..., Awaitable[Principal]]:
    """Dependency factory: the caller must hold `min_role` or higher, otherwise 403."""

    async def _require(principal: Annotated[Principal, Depends(get_principal)]) -> Principal:
        if not principal.role >= min_role:
            log.info(
                "authz_denied",
                tenant_id=principal.tenant_id,
                user_id=principal.user_id,
                role=principal.role.value,
                required_role=min_role.value,
            )
            raise Forbidden()
        return principal

    _require.__name__ = f"require_role_{min_role.value}"
    return _require


__all__ = [
    "DEV_TOKENS",
    "FIXTURE_TENANTS",
    "Principal",
    "Role",
    "get_principal",
    "require_role",
]
