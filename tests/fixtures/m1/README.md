# M1 placeholder data (synthetic)

Fictional data for the agent tools whose real services arrive in later milestones.
**Nothing here is real regulatory text** (INV-02, INV-04); the tenant policies are invented.

The regulation itself is no longer here: the "Synthetic AML Directive" (`syn-aml`, issued by the
invented "Synthetic Financial Intelligence Unit") is ingested from
`tests/fixtures/synthetic_regulator/` like any other instrument, and every agent tool reads it
from the corpus (M2, ADR-014).

- `public/`: placeholder data until its service exists: register obligations (M5), version and
  obligation diffs and source updates (M7). Records point into the corpus with readable
  references, resolved to ingested IDs when read (`services/fixture_refs.py`):
  `ref:version:syn-aml@2026`, `ref:provision:syn-aml@2026:Part II > s.13`.
  `tests/unit/services/test_fixture_refs.py` checks each reference names a row the sync
  creates, and that obligation provenance (path, page, offsets, parser) matches it exactly.
- `tenants/<tenant>/`: tenant-private policies (M6). `tenant-b` contains the marker
  `TENANT-B-CONFIDENTIAL-MARKER` so tests can prove it never reaches a `tenant-a` run (INV-13).

Version timeline: `syn-aml@2024` is in force from 2024-01-01 until `syn-aml@2026` supersedes it on
2026-01-01. Version 2026 tightened record retention from five to six years (s.13).
