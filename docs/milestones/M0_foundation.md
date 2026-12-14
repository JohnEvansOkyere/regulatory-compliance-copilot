# M0 — Platform foundation

**Status:** not started · **Depends on:** — · **Implements:** NFR-SEC, NFR-OBS (seams)

## Goal
A running FastAPI modular monolith with typed settings, structured redacting logs, correlation IDs, a stable
error envelope, health checks, and the auth/tenant seam every later endpoint and agent tool will use.
Tooling (`pyproject.toml`, `Makefile`, CI, `tests/architecture/`) already exists. Build on it.

## In scope
- `core/config.py`: `Settings(BaseSettings)` covering **every** key in `.env.example`, with typed enums for providers and `SecretStr` for keys. A validator rejects `AUTH_MODE=dev_tokens` unless `APP_ENV in {development, test}`.
- `core/logging.py`: structlog (console/JSON by `LOG_FORMAT`) plus a **redaction processor** that masks keys such as `text`, `content`, `quote`, `policy_text`, `prompt`, `completion`, `password`, `token`, `api_key`, and `authorization`, and truncates any string field over 200 chars to a hash.
- `core/correlation.py`: middleware that reads or creates `X-Correlation-ID`, binds it to the log context, and echoes it in responses.
- `core/errors.py`: an `AppError` hierarchy plus handlers that produce the envelope in `docs/API_CONTRACTS.md`. Unhandled exceptions become `internal_error`, with no traceback in the body.
- `core/security.py`: `Principal(tenant_id, user_id, role)`, with a `Role` ordered enum (`viewer < analyst < compliance_officer < admin`), `get_principal`, and a `require_role(min_role)` dependency. Dev tokens map to fixture tenants `tenant-a`/`tenant-b` × all roles. OIDC mode raises `NotImplementedError` (documented seam).
- `core/clock.py`, `core/ids.py`: `Clock`/`IdGenerator` protocols with system and fixed implementations.
- `main.py`: `create_app(settings: Settings | None = None)` and module-level `app`.
- `api/health.py`: `GET /health`, and `GET /health/ready` with a dependency-check registry (empty in M0).
- Empty packages: `domain/ ports/ services/ agents/ adapters/ api/ evals/`.

## Acceptance tests
- **M0-AT1** `GET /health` → 200 `{status:"ok", app, version, env}`.
- **M0-AT2** `X-Correlation-ID` is preserved when sent, otherwise generated, and is present on every response, including errors.
- **M0-AT3** `NotFound` → 404 envelope. An unexpected `RuntimeError` → 500 `internal_error` with no traceback text.
- **M0-AT4** The redaction processor masks `api_key`, `policy_text`, `prompt`, and long strings in a captured log event.
- **M0-AT5** `Settings(APP_ENV="demo", AUTH_MODE="dev_tokens")` raises a validation error.
- **M0-AT6** A protected route returns 401 without a token, 403 for an insufficient role, and the right `Principal` for a valid token.
- **M0-AT7** Every key in `.env.example` maps to a `Settings` field. The test parses the file, so drift fails CI.
- **M0-AT8** Architecture tests pass.

## Verify
`make check` · `make run` then `curl -s localhost:8000/health`

## Pitfalls
No DB yet. Tests use `create_app()` with explicit settings and never read the developer's `.env`.
