"""OpenID Connect access-token verification (ADR-024). Works with any OIDC provider that signs
with RS256 or ES256; AWS Cognito is the intended one.

A token is accepted only if its signature matches a key the issuer publishes, and its issuer,
audience and expiry are right. The tenant and role come from configured claims, and anything
missing, unknown or ambiguous grants nothing (fails closed).

Cognito access tokens carry the app client in `client_id` and have no `aud`, so `client_id` is
accepted as the audience only when `aud` is absent. Cognito ID tokens (`token_use: id`) are meant
for the browser app, not for an API, and are refused. Other providers have no such marker, so
`OIDC_AUDIENCE` must be an audience reserved for this API, not a browser app's client ID.

Signing keys are cached. A token naming an unknown key triggers a refresh at most once per
`MIN_REFRESH_SECONDS`, so made-up tokens can't flood the provider. The price: such a token can
delay the pick-up of a newly rotated key by that long (providers normally publish a new key before
using it). If the provider is down, keys already loaded stay usable for `MAX_KEY_AGE_SECONDS`,
then every token is refused.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Callable, Mapping
from typing import Any

import httpx
import jwt
import structlog

from financial_docs_copilot.domain.access import Principal, Role
from financial_docs_copilot.ports.identity import (
    IdentityProviderUnavailable,
    InvalidToken,
    NoAccessGranted,
)

log = structlog.get_logger(__name__)

ALGORITHMS = ("RS256", "ES256")  # asymmetric only: a public key can never be used to sign
LEEWAY_SECONDS = 30
REFRESH_AFTER_SECONDS = 3600
MIN_REFRESH_SECONDS = 30
COLD_RETRY_SECONDS = 2  # until the first successful load, when no token can be checked at all
MAX_KEY_AGE_SECONDS = 6 * 3600
MAX_TOKEN_CHARS = 16_384

# Names the system uses for its own records; never a customer.
RESERVED_TENANTS = frozenset({"system", "public"})
_TENANT = re.compile(r"[a-z0-9][a-z0-9_-]{0,62}")


class OidcTokenVerifier:
    def __init__(
        self,
        *,
        issuer: str,
        audience: str,
        tenant_claim: str,
        role_claim: str,
        client: httpx.AsyncClient | None = None,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._issuer = issuer
        self._audience = audience
        self._tenant_claim = tenant_claim
        self._role_claim = role_claim
        self._client = client or httpx.AsyncClient(timeout=5.0, follow_redirects=False)
        self._now = monotonic
        self._loading: asyncio.Task[None] | None = None
        self._keys: dict[str, jwt.PyJWK] = {}
        self._loaded_at: float | None = None
        self._tried_at: float | None = None

    async def aclose(self) -> None:
        if self._loading is not None:
            self._loading.cancel()
            await asyncio.gather(self._loading, return_exceptions=True)
        await self._client.aclose()

    # ------------------------------------------------------------ signing keys

    async def _get_json(self, url: str) -> Mapping[str, Any]:
        response = await self._client.get(url)
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            msg = "expected a JSON object"
            raise ValueError(msg)
        return data

    async def _load(self) -> dict[str, jwt.PyJWK]:
        config = await self._get_json(
            f"{self._issuer.rstrip('/')}/.well-known/openid-configuration"
        )
        if config.get("issuer") != self._issuer:
            msg = "discovery document names a different issuer"
            raise ValueError(msg)
        jwks_uri = config.get("jwks_uri")
        if not isinstance(jwks_uri, str) or not jwks_uri.startswith("https://"):
            msg = "discovery document has no https jwks_uri"
            raise ValueError(msg)
        keys: dict[str, jwt.PyJWK] = {}
        published = (await self._get_json(jwks_uri)).get("keys")
        if not isinstance(published, list):
            msg = "the key document has no list of keys"
            raise ValueError(msg)
        for raw in published:
            if not isinstance(raw, dict):
                continue
            if raw.get("use", "sig") != "sig" or not raw.get("kid"):
                continue
            try:
                key = jwt.PyJWK(raw)
            except jwt.PyJWTError:
                continue  # a key type we don't support: ignore it, keep the others
            if key.algorithm_name in ALGORITHMS:
                keys[raw["kid"]] = key
        if not keys:
            msg = "the provider publishes no usable signing keys"
            raise ValueError(msg)
        return keys

    def _age(self) -> float | None:
        return None if self._loaded_at is None else self._now() - self._loaded_at

    def _wants_refresh(self, kid: str | None) -> bool:
        age = self._age()
        unknown = kid is not None and kid not in self._keys
        return age is None or age > REFRESH_AFTER_SECONDS or unknown

    def _may_start(self) -> bool:
        wait = COLD_RETRY_SECONDS if self._loaded_at is None else MIN_REFRESH_SECONDS
        return self._tried_at is None or self._now() - self._tried_at >= wait

    async def _refresh(self) -> None:
        try:
            self._keys = await self._load()
            self._loaded_at = self._now()
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("oidc_keys_unavailable", error_type=type(exc).__name__)
        finally:
            self._loading = None

    async def _ensure_keys(self, kid: str | None = None) -> None:
        if self._wants_refresh(kid):
            # One load at a time, shared by every caller that needs it. No await separates the
            # check from the assignment, so two callers can't both start one.
            if self._loading is None and self._may_start():
                self._tried_at = self._now()
                self._loading = asyncio.create_task(self._refresh(), name="oidc-keys")
            if self._loading is not None:
                # shield: a caller that gives up (e.g. a readiness probe) doesn't stop the load.
                await asyncio.shield(self._loading)
        age = self._age()
        if age is None or age > MAX_KEY_AGE_SECONDS:
            raise IdentityProviderUnavailable

    async def ready(self) -> bool:
        try:
            await self._ensure_keys()
        except IdentityProviderUnavailable:
            return False
        return True

    # ------------------------------------------------------------ tokens

    async def verify(self, token: str) -> Principal:
        if len(token) > MAX_TOKEN_CHARS:
            raise InvalidToken("too_long")
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError:
            raise InvalidToken("malformed") from None
        kid = header.get("kid")
        if header.get("alg") not in ALGORITHMS or not isinstance(kid, str):
            raise InvalidToken("unsupported_header")
        await self._ensure_keys(kid)
        key = self._keys.get(kid)
        if key is None:
            raise InvalidToken("unknown_key")
        try:
            claims = jwt.decode(
                token,
                key,
                # The published key decides the algorithm, never the token's header alone.
                algorithms=[key.algorithm_name],
                issuer=self._issuer,
                leeway=LEEWAY_SECONDS,
                options={"require": ["exp", "iat", "iss", "sub"], "verify_aud": False},
            )
        except jwt.PyJWTError as exc:
            raise InvalidToken(type(exc).__name__) from None
        self._check_audience(claims)
        return self._principal(claims)

    def _check_audience(self, claims: Mapping[str, Any]) -> None:
        if claims.get("token_use", "access") != "access" or "at_hash" in claims:
            raise InvalidToken("not_an_access_token")
        aud = claims.get("aud", claims.get("client_id"))
        audiences = aud if isinstance(aud, list) else [aud]
        if self._audience not in audiences:
            raise InvalidToken("wrong_audience")

    def _principal(self, claims: Mapping[str, Any]) -> Principal:
        subject = claims["sub"]
        if not isinstance(subject, str) or not subject.strip():
            raise InvalidToken("no_subject")
        tenant = claims.get(self._tenant_claim)
        if not isinstance(tenant, str) or not _TENANT.fullmatch(tenant):
            raise NoAccessGranted("no_tenant")
        if tenant in RESERVED_TENANTS:
            raise NoAccessGranted("reserved_tenant")
        raw = claims.get(self._role_claim)
        values = raw if isinstance(raw, list) else [raw]
        roles = {role for role in Role if role.value in values}
        if len(roles) != 1:  # two roles is a provisioning mistake: don't pick the stronger one
            raise NoAccessGranted("no_role" if not roles else "several_roles")
        return Principal(tenant_id=tenant, user_id=subject, role=roles.pop())
