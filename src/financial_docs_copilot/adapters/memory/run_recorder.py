"""In-memory `RunRecorder` for unit and graph tests. Append-only, like the real one (INV-14)."""

from __future__ import annotations

from financial_docs_copilot.domain.runtime import AgentStepRecord, AuditEventRecord


class InMemoryRunRecorder:
    def __init__(self) -> None:
        self._steps: list[AgentStepRecord] = []
        self._audit: list[AuditEventRecord] = []

    async def record_step(self, step: AgentStepRecord) -> None:
        self._steps.append(step)

    async def record_audit(self, event: AuditEventRecord) -> None:
        self._audit.append(event)

    @property
    def steps(self) -> tuple[AgentStepRecord, ...]:
        return tuple(self._steps)

    @property
    def audit_events(self) -> tuple[AuditEventRecord, ...]:
        return tuple(self._audit)
