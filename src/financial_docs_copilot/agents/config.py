"""Agent contracts loaded from `config/agents.yaml` (INV-10, AGENTIC_DESIGN §4).

Loaded and validated at startup. It fails fast, listing every problem at once, when:
- an agent is unknown or missing, or a tool is unknown or listed twice;
- an agent is allow-listed for a state-changing tool (agents only read and draft, INV-11);
- a deterministic node has prompts or a token budget;
- an agent's budget is larger than the whole run's budget.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from financial_docs_copilot.agents.state import AGENT_NAMES
from financial_docs_copilot.agents.tools.definition import ToolDefinition
from financial_docs_copilot.domain.runtime import NodeMode
from financial_docs_copilot.ports.llm import PromptRef

_PROMPT_LABEL = re.compile(r"^(?P<id>[a-z][a-z0-9_]*/[a-z][a-z0-9_]*)\.v(?P<version>[1-9][0-9]*)$")


class AgentConfigError(ValueError):
    """`config/agents.yaml` is invalid. The message lists every problem found."""


class _ConfigModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class BudgetLimits(_ConfigModel):
    max_steps: int = Field(ge=1)
    max_tokens: int = Field(ge=0)
    max_seconds: int = Field(ge=1)
    per_item: bool = Field(
        default=False, description="Limits apply to each fanned-out item, not the whole run."
    )


class AgentSpec(_ConfigModel):
    mode: NodeMode
    tools: list[str] = Field(default_factory=list)
    budget: BudgetLimits
    prompts: list[str] = Field(default_factory=list)

    def prompt_ref(self, prompt_id: str) -> PromptRef:
        """The pinned version of `prompt_id` for this agent. Unconfigured prompts are an error."""
        for label in self.prompts:
            match = _PROMPT_LABEL.match(label)
            if match and match["id"] == prompt_id:
                return PromptRef(prompt_id=prompt_id, version=int(match["version"]))
        msg = f"prompt {prompt_id!r} is not configured for this agent"
        raise KeyError(msg)


class RunBudget(_ConfigModel):
    max_steps: int = Field(ge=1)
    max_tokens: int = Field(ge=1)
    max_seconds: int = Field(ge=1)


class _RunSection(_ConfigModel):
    max_steps: int = Field(ge=1)


class _FileModel(_ConfigModel):
    version: Literal[1]
    run: _RunSection
    agents: dict[str, AgentSpec]


class AgentsConfig(_ConfigModel):
    run: RunBudget
    agents: dict[str, AgentSpec]

    def agent(self, name: str) -> AgentSpec:
        return self.agents[name]


def _problems(parsed: _FileModel, tools: Mapping[str, ToolDefinition], run: RunBudget) -> list[str]:
    problems: list[str] = []
    for unknown in sorted(set(parsed.agents) - set(AGENT_NAMES)):
        problems.append(f"unknown agent {unknown!r}")
    for missing in sorted(set(AGENT_NAMES) - set(parsed.agents)):
        problems.append(f"agent {missing!r} is missing")

    for name, spec in sorted(parsed.agents.items()):
        if len(set(spec.tools)) != len(spec.tools):
            problems.append(f"{name}: a tool is listed twice")
        for tool_name in spec.tools:
            definition = tools.get(tool_name)
            if definition is None:
                problems.append(f"{name}: unknown tool {tool_name!r}")
            elif not definition.read_only:
                problems.append(f"{name}: tool {tool_name!r} changes state; agents may not hold it")
        for label in spec.prompts:
            if not _PROMPT_LABEL.match(label):
                problems.append(f"{name}: prompt {label!r} must look like 'area/name.v1'")
        if spec.mode == "deterministic" and (spec.prompts or spec.budget.max_tokens):
            problems.append(f"{name}: a deterministic node can't have prompts or a token budget")
        if spec.budget.max_tokens > run.max_tokens:
            problems.append(f"{name}: token budget exceeds the run budget")
        if spec.budget.max_seconds > run.max_seconds:
            problems.append(f"{name}: time budget exceeds the run budget")
        if spec.budget.max_steps > run.max_steps:
            problems.append(f"{name}: step budget exceeds the run budget")
    return problems


def parse_agents_config(
    raw: object,
    *,
    tools: Mapping[str, ToolDefinition],
    run_max_tokens: int,
    run_max_seconds: int,
) -> AgentsConfig:
    try:
        parsed = _FileModel.model_validate(raw)
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(part) for part in err['loc'])}: {err['msg']}" for err in exc.errors()
        )
        msg = f"invalid agent config: {details}"
        raise AgentConfigError(msg) from None
    run = RunBudget(
        max_steps=parsed.run.max_steps, max_tokens=run_max_tokens, max_seconds=run_max_seconds
    )
    problems = _problems(parsed, tools, run)
    if problems:
        msg = "invalid agent config: " + "; ".join(problems)
        raise AgentConfigError(msg)
    return AgentsConfig(run=run, agents=parsed.agents)


def load_agents_config(
    path: Path,
    *,
    tools: Mapping[str, ToolDefinition],
    run_max_tokens: int,
    run_max_seconds: int,
) -> AgentsConfig:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        msg = f"can't read agent config {path}: {type(exc).__name__}"
        raise AgentConfigError(msg) from None
    return parse_agents_config(
        raw, tools=tools, run_max_tokens=run_max_tokens, run_max_seconds=run_max_seconds
    )
