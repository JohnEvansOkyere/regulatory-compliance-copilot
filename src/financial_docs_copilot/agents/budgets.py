"""Step, token and time budgets per agent and per run (AGENTIC_DESIGN §1.5, M1-AT6).

A `BudgetGuard` is created for one node invocation. It counts that invocation's usage on top of
what the agent (and the run) already used, and says when a limit is hit. It never raises: the node
stops, keeps what it has, and returns a partial result marked `escalated`.

Per-item agents (Gap Analysis, fanned out per obligation) start each item from zero against their
own limits; run-wide limits still count everything. Parallel branches each add their own elapsed
time, so the run time budget is conservative.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal

from financial_docs_copilot.agents.config import AgentSpec, RunBudget
from financial_docs_copilot.agents.state import AgentUsage, BudgetUsage
from financial_docs_copilot.domain.errors import SafeError

BudgetLimit = Literal["steps", "tokens", "seconds", "run_steps", "run_tokens", "run_seconds"]


class BudgetGuard:
    def __init__(
        self,
        agent: str,
        spec: AgentSpec,
        run: RunBudget,
        used: BudgetUsage,
        monotonic: Callable[[], float],
        *,
        item_id: str | None = None,
    ) -> None:
        self.agent = agent
        self.item_id = item_id
        self._limits = spec.budget
        self._run = run
        self._monotonic = monotonic
        self._started = monotonic()
        self._prior_agent = AgentUsage() if spec.budget.per_item else used.for_agent(agent)
        self._prior_run = used.total
        self._steps = 0
        self._tokens_in = 0
        self._tokens_out = 0
        self._cost_usd_micros = 0
        self._exceeded: BudgetLimit | None = None

    # -------------------------------------------------------------- counting

    def _elapsed_ms(self) -> int:
        return max(0, round((self._monotonic() - self._started) * 1000))

    def _usage(self) -> AgentUsage:
        return AgentUsage(
            steps=self._steps,
            tokens_in=self._tokens_in,
            tokens_out=self._tokens_out,
            cost_usd_micros=self._cost_usd_micros,
            elapsed_ms=self._elapsed_ms(),
        )

    def _first_exceeded(self, steps: int) -> BudgetLimit | None:
        mine = self._prior_agent + self._usage()
        run = self._prior_run + self._usage()
        checks: list[tuple[BudgetLimit, bool]] = [
            ("steps", self._prior_agent.steps + steps > self._limits.max_steps),
            ("run_steps", self._prior_run.steps + steps > self._run.max_steps),
            ("tokens", mine.tokens > self._limits.max_tokens),
            ("run_tokens", run.tokens > self._run.max_tokens),
            ("seconds", mine.elapsed_ms > self._limits.max_seconds * 1000),
            ("run_seconds", run.elapsed_ms > self._run.max_seconds * 1000),
        ]
        return next((limit for limit, hit in checks if hit), None)

    def try_step(self) -> bool:
        """Count one more step (tool or LLM call) if the budget allows it.

        Returns False, without counting, once any limit is hit.
        """
        if self._exceeded is not None:
            return False
        limit = self._first_exceeded(self._steps + 1)
        if limit is not None:
            self._exceeded = limit
            return False
        self._steps += 1
        return True

    def add_tokens(self, tokens_in: int, tokens_out: int, cost_usd_micros: int = 0) -> None:
        self._cost_usd_micros += cost_usd_micros
        self._tokens_in += tokens_in
        self._tokens_out += tokens_out
        if self._exceeded is None:
            self._exceeded = self._first_exceeded(self._steps)

    def remaining_seconds(self) -> float:
        """Time left for one more call: the tighter of the agent's and the run's limit."""
        mine = self._limits.max_seconds - (self._prior_agent.elapsed_ms + self._elapsed_ms()) / 1000
        run = self._run.max_seconds - (self._prior_run.elapsed_ms + self._elapsed_ms()) / 1000
        return max(0.0, min(mine, run))

    def remaining_tokens(self) -> int:
        used = self._tokens_in + self._tokens_out
        mine = self._limits.max_tokens - self._prior_agent.tokens - used
        return max(1, min(mine, self._run.max_tokens - self._prior_run.tokens - used))

    def time_ran_out(self) -> None:
        """A call was cut off at `remaining_seconds`."""
        if self._exceeded is None:
            self._exceeded = "seconds"

    # -------------------------------------------------------------- results

    @property
    def exceeded(self) -> BudgetLimit | None:
        if self._exceeded is None:
            self._exceeded = self._first_exceeded(self._steps)
        return self._exceeded

    def delta(self) -> BudgetUsage:
        """This invocation's usage, for the node's `budget` update (the reducer adds it up)."""
        return BudgetUsage(per_agent={self.agent: self._usage()})

    def escalation_error(self) -> SafeError:
        limit = self.exceeded or "steps"
        return SafeError(
            code="budget_exceeded",
            message=f"The {self.agent} agent reached its {limit} budget; the result is partial.",
            node=self.agent,
            item_id=self.item_id,
        )
