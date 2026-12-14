# Product brief: RegComply GH (Regulatory Compliance Copilot)

## One line
An evidence-grounded, multi-agent copilot that helps compliance teams at Ghanaian financial institutions
**know what the rules require, find where their policies fall short, and act on regulatory change**,
with every finding traceable to the exact clause and every decision left to a human.

## Problem (hypothesis to validate)
Compliance teams at fintechs, savings & loans companies, microfinance institutions, and rural banks must interpret and
cross-reference a growing body of material:
- Bank of Ghana acts, directives, notices, and guidelines
- AML/CFT requirements
- KYC rules
- Data protection law
- Cyber security directives
- Their own internal policies and controls

Today this is manual. Officers search PDFs, maintain spreadsheets of obligations, and re-read whole documents
whenever a new notice lands. The likely costs are slow answers, missed or outdated obligations, inconsistent
gap assessments, and painful audit preparation.

_Status: hypothesis. Validate with 5+ discovery interviews (see Validation plan) before calling it confirmed._

## Users
| Persona | Job to be done | Module |
|---|---|---|
| Compliance officer | "What exactly are our obligations on X, as of today?" | Knowledge Assistant |
| Head of compliance / CCO | "Where does our KYC policy fall short, and how serious is it?" | Gap Analyzer |
| Risk and policy owners | "A new directive dropped. What changes for us, and who has to act?" | Change Analyzer |
| Internal audit | "Show me the evidence trail behind this assessment." | All (audit trail) |

## What the institution buys (three capabilities, not a chatbot)
1. **Regulatory intelligence**: a searchable, version-aware regulatory knowledge base and **obligation register**, with clause-level citations.
2. **Compliance assessment**: policy-vs-obligation gap analysis, producing an evidence-backed, reviewable report.
3. **Regulatory change management**: version diffs at the obligation level, impact on internal policies, and remediation tasks with human approval.

## MVP modules
| Module | Input | Output |
|---|---|---|
| **M-A Regulatory Knowledge Assistant** | question (+ as-of date, scope) | answer, cited provisions, applicability, limitations, or an abstention |
| **M-B Policy Gap Analyzer** | internal policy document + selected regulatory scope | coverage matrix (covered / partial / missing / unclear) per obligation, with evidence on both sides, suggested risk, and suggested action |
| **M-C Regulatory Change Analyzer** | two versions of an instrument (or a new instrument) | changed obligations (added / removed / tightened / relaxed), affected internal policy sections, an impact assessment, and draft remediation tasks |

## Differentiators
- **Obligation register as the core data asset**: atomic, cited, human-verified "the institution shall…" requirements. Gap and change analysis operate on obligations, not on raw chunks, so they're comparable, measurable, and auditable.
- **Time-aware**: every answer is resolved as of a date, and superseded and draft instruments are never presented as current.
- **Six-agent architecture with a strict authority boundary**: agents read and draft, and humans approve.
- **Measured, not claimed**: a public eval report covering retrieval, citations, abstention, obligation extraction, gap detection, and change detection.
- **Deployable where banks need it**: vendor-neutral, with a full local-model profile for on-prem and data-residency deployments.

## Non-goals
- Legal advice or certifying compliance
- Filing with or contacting regulators
- Transaction monitoring, AML screening, or fraud detection
- Core-banking integration
- Processing customer PII

## Commercial path (hypotheses)
- **Beachhead:** Ghanaian fintechs (PSPs, EMIs) and tier-2/3 institutions (S&Ls, MFIs, rural banks). They have lean compliance teams and real regulatory pressure.
- **Land:** Knowledge Assistant over the public corpus, offered as a free pilot.
- **Expand:** Gap Analyzer on the client's own policies, in a private tenant.
- **Retain:** Change Analyzer subscription.
- **Later:** other jurisdictions such as Nigeria (CBN) and Kenya (CBK) through new corpus packs, since the core is jurisdiction-agnostic.

## Validation plan (run in parallel with building)
Hold 5+ conversations with compliance staff at fintechs and MFIs. Ask:
- How many regulatory documents do you track?
- How do you learn about new directives?
- How long does a policy gap review take today, and who does it?
- What tools do you use (spreadsheets, consultants, GRC software)?
- What would make you trust an AI finding?
- Hosting and data constraints: can policies leave your network?
- Who signs off on buying tools, and at what price would a pilot make sense?

Record notes (anonymised) in `docs/discovery/`. Update this brief with what you learn.
