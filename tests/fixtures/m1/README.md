# M1 fixtures (synthetic)

Fictional data for the M1 stub tools and graph tests. **Nothing here is real regulatory text**
(INV-02, INV-04): "Synthetic AML Directive" (`syn-aml`) and its "Synthetic Financial Intelligence
Unit" are invented, and so are the tenant policies.

- `public/`: the shared regulatory side (provisions, definitions, cross-references, obligations,
  source updates, version diffs).
- `tenants/<tenant>/`: tenant-private policies. `tenant-b` contains the marker
  `TENANT-B-CONFIDENTIAL-MARKER` so tests can prove it never reaches a `tenant-a` run (INV-13).

Version timeline: `syn-aml-v1` is in force from 2024-01-01 to 2026-01-01; `syn-aml-v2` from
2026-01-01. Version 2 tightened record retention from five to six years.
