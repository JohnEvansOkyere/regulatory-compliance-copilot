"""Deterministic coverage reconciliation and suggested-risk rules (INV-06, INV-09).

The LLM judges coverage from text. Numeric thresholds (amounts, periods, deadlines) are compared by
code, and code wins: a policy that is numerically *weaker* than the obligation can't be
"covered". Risk is a rule-matrix *suggestion* with a stated basis, never a confidence score.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from financial_docs_copilot.domain._base import DomainModel
from financial_docs_copilot.domain.findings import Coverage, SuggestedRisk
from financial_docs_copilot.domain.obligations import Modality

ThresholdResult = Literal["meets", "stricter", "weaker", "not_comparable"]

_BASE_RISK: dict[Coverage, SuggestedRisk] = {
    "missing": "high",
    "partial": "medium",
    "unclear": "medium",
    "covered": "low",
}
_ORDER: tuple[SuggestedRisk, ...] = ("low", "medium", "high")


class CoverageDecision(DomainModel):
    coverage: Coverage
    overridden: bool
    basis: str | None = None


class RiskSuggestion(DomainModel):
    risk: SuggestedRisk
    basis: str


def reconcile_coverage(
    assessed: Coverage, thresholds: Sequence[ThresholdResult]
) -> CoverageDecision:
    """Apply deterministic threshold comparisons on top of the assessed coverage."""
    if assessed == "covered" and "weaker" in thresholds:
        return CoverageDecision(
            coverage="partial",
            overridden=True,
            basis="A policy threshold is weaker than the obligation's (deterministic comparison).",
        )
    return CoverageDecision(coverage=assessed, overridden=False)


def suggest_risk(
    coverage: Coverage, modality: Modality, thresholds: Sequence[ThresholdResult]
) -> RiskSuggestion:
    risk = _BASE_RISK[coverage]
    reasons = [f"coverage is {coverage}"]
    if "weaker" in thresholds and risk == "low":
        risk = "medium"
        reasons.append("a policy threshold is weaker than required")
    if modality in ("may", "should") and risk == "high":
        risk = "medium"
        reasons.append(f"the provision says '{modality}', not 'shall'")
    return RiskSuggestion(risk=risk, basis="Rule matrix: " + "; ".join(reasons) + ".")


def max_risk(risks: Sequence[SuggestedRisk]) -> SuggestedRisk | None:
    return max(risks, key=_ORDER.index) if risks else None
