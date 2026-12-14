"""Budgets: stop, keep the partial result, escalate; never raise (M1-AT6, slice 1 part)."""

from __future__ import annotations

from financial_docs_copilot.agents.budgets import BudgetGuard
from financial_docs_copilot.agents.config import AgentSpec, BudgetLimits, RunBudget
from financial_docs_copilot.agents.state import AgentUsage, BudgetUsage
from unit.agents.support import FakeMonotonic

RUN = RunBudget(max_steps=20, max_tokens=10_000, max_seconds=100)


def _spec(
    steps: int = 3, tokens: int = 1_000, seconds: int = 10, per_item: bool = False
) -> AgentSpec:
    return AgentSpec(
        mode="workflow",
        budget=BudgetLimits(
            max_steps=steps, max_tokens=tokens, max_seconds=seconds, per_item=per_item
        ),
    )


def _guard(
    spec: AgentSpec | None = None,
    used: BudgetUsage | None = None,
    clock: FakeMonotonic | None = None,
    run: RunBudget = RUN,
) -> BudgetGuard:
    return BudgetGuard(
        "gap_analysis", spec or _spec(), run, used or BudgetUsage(), clock or FakeMonotonic()
    )


def test_step_budget_stops_without_raising() -> None:
    guard = _guard()
    assert [guard.try_step() for _ in range(5)] == [True, True, True, False, False]
    assert guard.exceeded == "steps"
    assert guard.delta().for_agent("gap_analysis").steps == 3


def test_escalation_error_is_safe_and_names_the_limit() -> None:
    guard = _guard(_spec(steps=1))
    guard.try_step()
    guard.try_step()
    error = guard.escalation_error()
    assert error.code == "budget_exceeded"
    assert error.node == "gap_analysis"
    assert "steps" in error.message


def test_prior_usage_counts_against_the_agent() -> None:
    used = BudgetUsage(per_agent={"gap_analysis": AgentUsage(steps=3)})
    guard = _guard(used=used)
    assert guard.try_step() is False


def test_per_item_budget_starts_fresh_for_each_item() -> None:
    used = BudgetUsage(per_agent={"gap_analysis": AgentUsage(steps=3, tokens_in=900)})
    guard = _guard(_spec(per_item=True), used=used)
    assert guard.try_step() is True


def test_run_budget_still_applies_to_per_item_agents() -> None:
    used = BudgetUsage(per_agent={"research": AgentUsage(steps=20)})
    guard = _guard(_spec(per_item=True), used=used)
    assert guard.try_step() is False
    assert guard.exceeded == "run_steps"


def test_token_budget() -> None:
    guard = _guard()
    assert guard.try_step()
    guard.add_tokens(600, 500)
    assert guard.exceeded == "tokens"
    assert guard.try_step() is False


def test_time_budget() -> None:
    clock = FakeMonotonic()
    guard = _guard(clock=clock)
    assert guard.try_step()
    clock.advance(11)
    assert guard.try_step() is False
    assert guard.exceeded == "seconds"
    assert guard.delta().for_agent("gap_analysis").elapsed_ms == 11_000


def test_delta_reports_only_this_invocation() -> None:
    used = BudgetUsage(per_agent={"gap_analysis": AgentUsage(steps=1, tokens_in=10)})
    guard = _guard(used=used)
    guard.try_step()
    guard.add_tokens(5, 7)
    assert guard.delta().for_agent("gap_analysis") == AgentUsage(steps=1, tokens_in=5, tokens_out=7)
