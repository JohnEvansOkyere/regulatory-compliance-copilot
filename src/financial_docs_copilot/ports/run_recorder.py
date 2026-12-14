"""Where the agent runtime writes step traces and audit events (INV-12).

In-memory for unit tests; the SQLAlchemy implementation arrives with the M1 persistence slice.
Audit events are append-only (INV-14): there is no update or delete method.
"""

from __future__ import annotations

from typing import Protocol

from financial_docs_copilot.domain.runtime import AgentStepRecord, AuditEventRecord


class RunRecorder(Protocol):
    async def record_step(self, step: AgentStepRecord) -> None: ...

    async def record_audit(self, event: AuditEventRecord) -> None: ...
