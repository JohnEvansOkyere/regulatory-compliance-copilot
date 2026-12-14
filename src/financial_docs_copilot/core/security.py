"""Caller identity and the tenant seam (INV-13, M0-AT6).

Every later endpoint and agent tool gets a `Principal` and scopes data access by its `tenant_id`.
Two modes:
- `dev_tokens`: static bearer tokens for fixture tenants. Only in development/test; the Settings
  validator enforces that, and `get_principal` checks again in case validation was bypassed.
- `oidc`: a documented seam, not implemented yet (raises `NotImplementedError`, so it fails closed).
"""

from __future__ import annotations

import hmac
from collections.abc import Awaitable, Callable
from enum import StrEnum
from typing import Annotated

import structlog
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict

from financial_docs_copilot.core.config import DEV_TOKEN_ENVS, AuthMode, Settings, get_settings
from financial_docs_copilot.core.errors import Forbidden, Unauthenticated

log = structlog.get_logger(__name__)


class Role(StrEnum):
    """Roles, ordered by privilege: viewer < analyst < compliance_officer < admin."""

    VIEWER = "viewer"
    ANALYST = "analyst"
    COMPLIANCE_OFFICER = "compliance_officer"
    ADMIN = "admin"

    @property
    def rank(self) -> int:
        return _ROLE_RANK[self]

    def __lt__(self, other: str) -> bool:
        if not isinstance(other, Role):
            return NotImplemented
        return self.rank < other.rank

    def __le__(self, other: str) -> bool:
        if not isinstance(other, Role):
            return NotImplemented
        return self.rank <= other.rank

    def __gt__(self, other: str) -> bool:
        if not isinstance(other, Role):
            return NotImplemented
        return self.rank > other.rank

    def __ge__(self, other: str) -> bool:
        if not isinstance(other, Role):
            return NotImplemented
        return self.rank >= other.rank


_ROLE_RANK: dict[Role, int] = {role: rank for rank, role in enumerate(Role)}


class Principal(BaseModel):
    """Who is calling, for which tenant, with which role."""

    model_config = ConfigDict(frozen=True)

    tenant_id: str
    user_id: str
    role: Role


FIXTURE_TENANTS: tuple[str, ...] = ("tenant-a", "tenant-b")

# token -> principal, e.g. "dev-tenant-a-analyst". Dev/test only; never valid in other envs.
DEV_TOKENS: dict[str, Principal] = {
    f"dev-{tenant}-{role.value}": Principal(
        tenant_id=tenant, user_id=f"{tenant}-{role.value}", role=role
    )
    for tenant in FIXTURE_TENANTS
    for role in Role
}

_bearer = HTTPBearer(auto_error=False, description="Bearer token (dev tokens in development/test)")


def _lookup_dev_token(token: str) -> Principal | None:
    found: Principal | None = None
    # Compare against every token in constant time rather than a dict lookup.
    for candidate, principal in DEV_TOKENS.items():
        if hmac.compare_digest(candidate.encode(), token.encode()):
            found = principal
    return found


async def get_principal(
    settings: Annotated[Settings, Depends(get_settings)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Principal:
    """Resolve the caller. Fails closed: no credentials or unknown credentials give 401."""
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise Unauthenticated()

    if settings.auth_mode is AuthMode.OIDC:
        msg = "OIDC authentication is a documented seam and is not implemented yet."
        raise NotImplementedError(msg)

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
