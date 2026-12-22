"""Turning a bearer token into a caller (INV-13, INV-16).

The identity provider says who the caller is, which tenant they belong to and which role they
hold. Nothing in the request body, the URL or a model's output can change that.
"""

from __future__ import annotations

from typing import Protocol

from financial_docs_copilot.domain.access import Principal


class InvalidToken(Exception):
    """The token can't be trusted (bad signature, expired, wrong issuer or audience, …).
    `reason` is a stable code for logs; it never contains the token or its contents."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class NoAccessGranted(Exception):
    """The token is genuine, but it doesn't grant exactly one known role in one tenant."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class IdentityProviderUnavailable(Exception):
    """The provider's signing keys can't be loaded, so no token can be checked."""


class TokenVerifier(Protocol):
    async def verify(self, token: str) -> Principal:
        """Raises InvalidToken, NoAccessGranted or IdentityProviderUnavailable."""
        ...

    async def ready(self) -> bool:
        """Usable signing keys are loaded (fetching them if needed)."""
        ...

    async def aclose(self) -> None: ...
