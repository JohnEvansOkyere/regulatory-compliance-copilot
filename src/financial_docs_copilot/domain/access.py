"""Who is acting, and with what authority (INV-11, INV-13).

These live in `domain` so that the agent runtime and services can reason about roles and tenant
scope without importing the HTTP layer. `core.security` re-exports them for the API.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict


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
    """Who is calling, for which tenant, with which role.

    AGENTIC_DESIGN §3 calls the state field's type `PrincipalRef`; this is that type.
    """

    model_config = ConfigDict(frozen=True)

    tenant_id: str
    user_id: str
    role: Role


__all__ = ["Principal", "Role"]
