# M10 — Product surface, demo, and benchmark

**Status:** not started · **Depends on:** M9 · **Implements:** AC-16

## Goal
Make the value obvious to a recruiter in 3 minutes and to a bank in a 30-minute pilot conversation, without weakening any control.

## In scope
- **Reviewer UI** (Next.js or HTMX per ADR):
  - Ask: chat with expandable citations that open the provision with the quote highlighted, plus an amendment-chain badge.
  - Gap analysis: the coverage matrix and a side-by-side view of the obligation and the policy span, with accept, edit, and reject.
  - Change analysis: a diff view, impact, and task approval.
  - Approvals inbox.
  - Run trace viewer: a graph timeline with tools, tokens, and cost.
  - Report preview and export.
- **MCP server** exposing read-only tools (`search_regulations`, `get_provision`, `list_obligations`) with token auth and tenant scope, so analysts can use the corpus from Claude or IDE clients.
- **`make demo`:** seeds tenants, the synthetic regulator, a real corpus pack, and synthetic policies. It runs one of each module and prints URLs.
- **`docs/BENCHMARK.md`:** consolidates the M3–M9 eval reports. Measured numbers only, with n, CIs, configs, cost, latency, and limitations.
- **Walkthrough:** a 3–5 minute video following the demo narrative in `docs/ACCEPTANCE_CRITERIA.md`, linked from the README.
- **Optional hosted demo** (public corpus + synthetic policies only, auth on). Deploying a **local-model profile** via docker compose shows on-prem feasibility.
- **Pilot pack** `docs/pilot/`: a one-page overview, a security and data-flow summary, deployment options, the pilot success criteria template, and the limitations statement.

## Acceptance tests
- **M10-AT1** `make demo` works from a clean clone with only Docker + uv installed.
- **M10-AT2** Every UI citation opens the right provision and version with the quote highlighted.
- **M10-AT3** The UI performs no authorisation of its own. Every permission is proven by API tests.
- **M10-AT4** MCP tools are read-only, tenant-scoped, and covered by tests.
- **M10-AT5** README metrics, screenshots, and status match the committed reports.
