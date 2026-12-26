"""OIDC access-token verification fails closed (ADR-024, INV-13). Offline: a mock provider."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import time
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from financial_docs_copilot.adapters.auth.oidc import (
    COLD_RETRY_SECONDS,
    MAX_KEY_AGE_SECONDS,
    MIN_REFRESH_SECONDS,
    REFRESH_AFTER_SECONDS,
    OidcTokenVerifier,
)
from financial_docs_copilot.domain.access import Principal, Role
from financial_docs_copilot.ports.identity import (
    IdentityProviderUnavailable,
    InvalidToken,
    NoAccessGranted,
)

pytestmark = pytest.mark.anyio

ISSUER = "https://login.examplia.invalid/pool-1"
AUDIENCE = "regcomply-api"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def jwk(key: rsa.RSAPrivateKey, kid: str, **extra: Any) -> dict[str, Any]:
    public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    return {**public, "kid": kid, "use": "sig", "alg": "RS256", **extra}


class Provider:
    """A fake identity provider that can rotate keys, go down or lie."""

    def __init__(self) -> None:
        self.keys = [jwk(KEY, "k1")]
        self.issuer = ISSUER
        self.jwks_uri = f"{ISSUER}/jwks"
        self.down = False
        self.jwks_requests = 0
        self.delay = 0.0

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(self.delay)
        if self.down:
            raise httpx.ConnectError("down")
        if request.url.path.endswith("/openid-configuration"):
            return httpx.Response(200, json={"issuer": self.issuer, "jwks_uri": self.jwks_uri})
        self.jwks_requests += 1
        return httpx.Response(200, json={"keys": self.keys})


class Ticker:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def make(provider: Provider, ticker: Ticker | None = None, **claims: str) -> OidcTokenVerifier:
    return OidcTokenVerifier(
        issuer=ISSUER,
        audience=AUDIENCE,
        tenant_claim=claims.get("tenant_claim", "tenant_id"),
        role_claim=claims.get("role_claim", "role"),
        client=httpx.AsyncClient(transport=httpx.MockTransport(provider)),
        monotonic=ticker or Ticker(),
    )


def token(
    key: rsa.RSAPrivateKey = KEY, kid: str = "k1", drop: str | None = None, **changes: Any
) -> str:
    now = int(time.time())
    claims: dict[str, Any] = {
        "iss": ISSUER, "aud": AUDIENCE, "sub": "user-1", "iat": now, "exp": now + 300,
        "tenant_id": "bank-a", "role": "analyst",
    } | changes  # fmt: skip
    if drop:
        del claims[drop]
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": kid})


async def test_valid_token_gives_the_principal_from_its_claims() -> None:
    principal = await make(Provider()).verify(token())
    assert principal == Principal(tenant_id="bank-a", user_id="user-1", role=Role.ANALYST)


async def test_cognito_access_token_shape_is_accepted() -> None:
    verifier = make(Provider(), role_claim="cognito:groups")
    good = token(
        drop="aud", client_id=AUDIENCE, token_use="access",
        **{"cognito:groups": ["compliance_officer", "eu-west-1_newsletter"]},
    )  # fmt: skip
    assert (await verifier.verify(good)).role is Role.COMPLIANCE_OFFICER


@pytest.mark.parametrize(
    ("bad", "reason"),
    [
        (lambda: token(key=OTHER_KEY), "InvalidSignatureError"),
        (lambda: token(exp=int(time.time()) - 120), "ExpiredSignatureError"),
        (lambda: token(nbf=int(time.time()) + 600), "ImmatureSignatureError"),
        (lambda: token(iss="https://evil.invalid"), "InvalidIssuerError"),
        (lambda: token(aud="another-app"), "wrong_audience"),
        (lambda: token(aud="another-app", client_id=AUDIENCE), "wrong_audience"),
        (lambda: token(drop="aud"), "wrong_audience"),
        (lambda: token(token_use="id"), "not_an_access_token"),
        (lambda: token(at_hash="abc"), "not_an_access_token"),
        (lambda: token(drop="exp"), "MissingRequiredClaimError"),
        (lambda: token(drop="sub"), "MissingRequiredClaimError"),
        (lambda: token(kid="unknown"), "unknown_key"),
        (lambda: "not.a.token", "malformed"),
        (lambda: "x" * 20_000, "too_long"),
        (lambda: "dev-tenant-a-admin", "malformed"),
    ],
)
async def test_untrustworthy_tokens_are_refused(bad: Any, reason: str) -> None:
    with pytest.raises(InvalidToken) as refused:
        await make(Provider()).verify(bad())
    assert refused.value.reason == reason


def _part(value: dict[str, Any] | bytes) -> bytes:
    raw = value if isinstance(value, bytes) else json.dumps(value).encode()
    return base64.urlsafe_b64encode(raw).rstrip(b"=")


@pytest.mark.parametrize("alg", ["none", "HS256"])
async def test_algorithm_tricks_are_refused(alg: str) -> None:
    """Unsigned tokens, and tokens 'signed' with the *public* key as a shared secret."""
    payload = token().split(".")[1].encode()
    signed = _part({"alg": alg, "typ": "JWT", "kid": "k1"}) + b"." + payload
    public = KEY.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    signature = b"" if alg == "none" else hmac.new(public, signed, hashlib.sha256).digest()
    with pytest.raises(InvalidToken, match="unsupported_header"):
        await make(Provider()).verify((signed + b"." + _part(signature)).decode())


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"role": "superuser"}, "no_role"),
        ({"role": None}, "no_role"),
        ({"role": ["analyst", "admin"]}, "several_roles"),
        ({"tenant_id": None}, "no_tenant"),
        ({"tenant_id": ""}, "no_tenant"),
        ({"tenant_id": "system"}, "reserved_tenant"),
        ({"tenant_id": "bank-a' OR 1=1"}, "no_tenant"),
        ({"tenant_id": ["bank-a", "bank-b"]}, "no_tenant"),
    ],
)
async def test_genuine_token_without_clear_access_grants_nothing(
    changes: dict[str, Any], reason: str
) -> None:
    with pytest.raises(NoAccessGranted) as refused:
        await make(Provider()).verify(token(**changes))
    assert refused.value.reason == reason


async def test_rotated_key_is_picked_up_and_made_up_keys_cannot_flood_the_provider() -> None:
    provider, ticker = Provider(), Ticker()
    verifier = make(provider, ticker)
    await verifier.verify(token())
    provider.keys = [jwk(OTHER_KEY, "k2")]
    for _ in range(20):
        with pytest.raises(InvalidToken, match="unknown_key"):
            await verifier.verify(token(kid="made-up"))
    assert provider.jwks_requests == 1
    ticker.now += MIN_REFRESH_SECONDS
    assert (await verifier.verify(token(key=OTHER_KEY, kid="k2"))).user_id == "user-1"
    with pytest.raises(InvalidToken, match="unknown_key"):  # the retired key stops working
        await verifier.verify(token())
    assert provider.jwks_requests == 2


async def test_provider_outage_uses_known_keys_for_a_limited_time() -> None:
    provider, ticker = Provider(), Ticker()
    verifier = make(provider, ticker)
    assert await verifier.ready()
    provider.down = True
    ticker.now += REFRESH_AFTER_SECONDS + 1
    assert (await verifier.verify(token())).tenant_id == "bank-a"
    ticker.now += MAX_KEY_AGE_SECONDS
    with pytest.raises(IdentityProviderUnavailable):
        await verifier.verify(token())
    assert not await verifier.ready()


@pytest.mark.parametrize(
    "lie",
    [
        {"issuer": "https://evil.invalid"},
        {"jwks_uri": "http://plain"},
        {"keys": []},
        {"keys": None},
        {"keys": ["x"]},
    ],
)
async def test_untrustworthy_provider_setup_loads_no_keys(lie: dict[str, Any]) -> None:
    provider = Provider()
    for name, value in lie.items():
        setattr(provider, name, value)
    with pytest.raises(IdentityProviderUnavailable):
        await make(provider).verify(token())


async def test_encryption_keys_are_not_used_to_check_signatures() -> None:
    provider = Provider()
    provider.keys = [jwk(KEY, "k1", use="enc"), jwk(OTHER_KEY, "k2")]
    with pytest.raises(InvalidToken, match="unknown_key"):
        await make(provider).verify(token())


async def test_simultaneous_requests_share_one_key_load() -> None:
    """At a cold start, and again when a key is rotated, everyone waits for the same load."""
    provider, ticker = Provider(), Ticker()
    provider.delay = 0.02
    verifier = make(provider, ticker)
    await asyncio.gather(*(verifier.verify(token()) for _ in range(10)))
    assert provider.jwks_requests == 1
    provider.keys = [jwk(OTHER_KEY, "k2")]
    ticker.now += MIN_REFRESH_SECONDS
    await asyncio.gather(*(verifier.verify(token(key=OTHER_KEY, kid="k2")) for _ in range(10)))
    assert provider.jwks_requests == 2


async def test_a_caller_that_gives_up_does_not_stop_the_load() -> None:
    provider = Provider()
    provider.delay = 0.05
    verifier = make(provider)
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.01):
            await verifier.ready()
    assert (await verifier.verify(token())).user_id == "user-1"
    assert provider.jwks_requests == 1


async def test_brief_outage_at_startup_is_retried_soon() -> None:
    provider, ticker = Provider(), Ticker()
    provider.down = True
    verifier = make(provider, ticker)
    assert not await verifier.ready()
    provider.down = False
    assert not await verifier.ready()  # too soon to ask again
    ticker.now += COLD_RETRY_SECONDS
    assert await verifier.ready()
    await verifier.aclose()
