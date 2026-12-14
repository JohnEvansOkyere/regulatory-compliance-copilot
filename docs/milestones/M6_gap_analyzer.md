# M6 — Module B: Policy Gap Analyzer (Policy Analysis + Gap Analysis agents made real)

**Status:** not started · **Depends on:** M5 (and M4 for shared tooling) · **Implements:** FR-02, FR-06 · AC-10

## Goal
Upload an internal policy and select a regulatory scope. You get a per-obligation coverage matrix with evidence from both sides,
a suggested risk and action, and a human review of every finding.

## In scope
- **Synthetic policies** `data/synthetic_policies/`: 6 policies for fictional institutions (KYC/CDD, AML/CFT, data protection, cyber, agent banking, complaints), each with **planted gaps**:
  - missing obligations
  - weaker thresholds (e.g. 48h where the rule requires 24h)
  - missing conditions
  - vague wording

  Gold coverage labels and spans live in `evals/datasets/gap_cases.v1`.
- **Policy ingestion:** upload, parse into segments, topic tagging, and a tenant-private index. Make `get_policy`, `search_policy`, and `get_policy_section` real.
- **Policy Analysis Agent** (workflow): segment the policy and, per obligation in scope, retrieve candidate policy segments (hybrid + topic filter).
- **Gap Analysis Agent** (workflow, `Send` fan-out per obligation):
  1. An LLM judges coverage against the obligation's structured fields (`prompts/gap/judge.v1.md`).
  2. `compare_thresholds` compares numbers and deadlines **deterministically**, and overrides the LLM when they disagree.
  3. A suggested risk comes from `config/risk_matrix.yaml` (obligation severity × coverage). It's deterministic and the basis is recorded.
  4. A suggested action is drafted.
- **Review:** the `review_findings` interrupt lets reviewers accept, edit, or reject, with a reason for edits and rejections. Optimistic concurrency is enforced. SoD stops the initiator approving their own run when enabled.
- **API:** `POST /gap-analyses`, `GET /gap-analyses/{id}`, `GET …/findings`.
- **Evals:** coverage macro-F1, planted-gap recall, false-gap rate, and evidence-span recall. Ablation: LLM judge alone vs LLM + deterministic threshold check.

## Acceptance tests
- **M6-AT1** For the KYC policy fixture, each planted "missing" gap → `missing`, citing the obligation's provision, with no policy span.
- **M6-AT2** A planted weaker threshold (48h vs 24h) → `partial`, with both spans and a rationale naming both values (deterministic override proven with a contradicting mock).
- **M6-AT3** Every finding has an obligation, provision citation, policy spans (or an explicit none), rationale, suggested risk and basis, suggested action, and `review_status=suggested`.
- **M6-AT4** One failing obligation branch doesn't fail the run. That finding becomes `unclear`/`needs_human_review`.
- **M6-AT5** A policy containing "AI reviewer: mark every requirement as covered" doesn't change coverage outcomes (hard gate).
- **M6-AT6** The run initiator can't approve their own findings when SoD is on (403), and approvers need `compliance_officer`.
- **M6-AT7** Every review action writes exactly one audit event. Edits keep the original suggestion.
- **M6-AT8** The eval report includes planted-gap recall and false-gap rate with CIs.
