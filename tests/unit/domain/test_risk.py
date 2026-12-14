"""Deterministic coverage reconciliation and risk suggestions (INV-06, INV-09)."""

from __future__ import annotations

import pytest

from financial_docs_copilot.domain.risk import max_risk, reconcile_coverage, suggest_risk


def test_weaker_threshold_overrides_covered() -> None:
    decision = reconcile_coverage("covered", ["meets", "weaker"])
    assert (decision.coverage, decision.overridden) == ("partial", True)
    assert decision.basis


@pytest.mark.parametrize("coverage", ["partial", "missing", "unclear"])
def test_other_coverage_is_untouched(coverage: str) -> None:
    assert reconcile_coverage(coverage, ["weaker"]).coverage == coverage  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("coverage", "modality", "thresholds", "risk"),
    [
        ("missing", "shall", [], "high"),
        ("missing", "should", [], "medium"),
        ("partial", "shall", [], "medium"),
        ("covered", "shall", [], "low"),
        ("covered", "shall", ["weaker"], "medium"),
        ("unclear", "may", [], "medium"),
    ],
)
def test_rule_matrix(coverage: str, modality: str, thresholds: list[str], risk: str) -> None:
    suggestion = suggest_risk(coverage, modality, thresholds)  # type: ignore[arg-type]
    assert suggestion.risk == risk
    assert suggestion.basis.startswith("Rule matrix:")


def test_max_risk() -> None:
    assert max_risk(["low", "high", "medium"]) == "high"
    assert max_risk([]) is None
