"""Agent contracts: load and fail fast (INV-10, M1 spec: config/agents.yaml)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi import FastAPI

from financial_docs_copilot.agents.config import (
    AgentConfigError,
    AgentsConfig,
    load_agents_config,
    parse_agents_config,
)
from financial_docs_copilot.agents.state import AGENT_NAMES
from financial_docs_copilot.agents.tools.definition import ToolDefinition
from financial_docs_copilot.agents.tools.stubs import tool_catalog
from unit.agents.support import AGENTS_YAML


def _raw() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(AGENTS_YAML.read_text(encoding="utf-8"))
    return data


def _parse(raw: object, tools: dict[str, ToolDefinition] | None = None) -> AgentsConfig:
    return parse_agents_config(
        raw, tools=tools or tool_catalog(), run_max_tokens=200_000, run_max_seconds=900
    )


def test_shipped_config_is_valid_and_complete(agents_config: AgentsConfig) -> None:
    assert set(agents_config.agents) == set(AGENT_NAMES)
    assert agents_config.agent("research").mode == "agentic"
    assert agents_config.agent("citation_verifier").mode == "deterministic"
    assert agents_config.agent("gap_analysis").budget.per_item is True
    assert agents_config.run.max_tokens == 200_000


def test_budgets_match_agentic_design(agents_config: AgentsConfig) -> None:
    """The budgets AGENTIC_DESIGN §4 states explicitly."""
    tokens = {name: spec.budget.max_tokens for name, spec in agents_config.agents.items()}
    assert tokens["research"] == 30_000
    assert tokens["policy_analysis"] == 20_000
    assert tokens["gap_analysis"] == 3_000
    assert tokens["monitoring"] == 40_000
    assert tokens["reporting"] == 15_000
    assert agents_config.agent("supervisor").budget.max_steps == 10


def test_allow_lists_match_agentic_design(agents_config: AgentsConfig) -> None:
    tools = {name: set(spec.tools) for name, spec in agents_config.agents.items()}
    assert tools["supervisor"] == {"classify_intent", "decompose_question"}
    assert tools["policy_analysis"] == {"get_policy", "search_policy", "get_policy_section"}
    assert tools["gap_analysis"] == {"get_obligation", "search_policy", "compare_thresholds"}
    assert tools["reporting"] == {"render_report"}
    assert tools["citation_verifier"] == set()
    assert "diff_versions" not in tools["research"]


def test_prompt_ref_is_pinned(agents_config: AgentsConfig) -> None:
    ref = agents_config.agent("gap_analysis").prompt_ref("gap_analysis/assess_coverage")
    assert ref.label == "gap_analysis/assess_coverage.v1"
    with pytest.raises(KeyError):
        agents_config.agent("gap_analysis").prompt_ref("gap_analysis/unknown")


def test_unknown_agent_fails() -> None:
    raw = _raw()
    raw["agents"]["shadow_agent"] = raw["agents"]["reporting"]
    with pytest.raises(AgentConfigError, match="unknown agent 'shadow_agent'"):
        _parse(raw)


def test_missing_agent_fails() -> None:
    raw = _raw()
    del raw["agents"]["monitoring"]
    with pytest.raises(AgentConfigError, match="'monitoring' is missing"):
        _parse(raw)


def test_unknown_tool_fails() -> None:
    raw = _raw()
    raw["agents"]["research"]["tools"].append("send_email")
    with pytest.raises(AgentConfigError, match="unknown tool 'send_email'"):
        _parse(raw)


def test_state_changing_tool_fails() -> None:
    catalog = tool_catalog()
    from dataclasses import replace

    catalog["render_report"] = replace(catalog["render_report"], read_only=False)
    with pytest.raises(AgentConfigError, match="changes state"):
        _parse(_raw(), catalog)


def test_deterministic_node_cannot_have_prompts() -> None:
    raw = _raw()
    raw["agents"]["citation_verifier"]["prompts"] = ["verifier/check.v1"]
    with pytest.raises(AgentConfigError, match="deterministic"):
        _parse(raw)


def test_agent_budget_cannot_exceed_run_budget() -> None:
    raw = _raw()
    raw["agents"]["monitoring"]["budget"]["max_tokens"] = 999_999
    with pytest.raises(AgentConfigError, match="exceeds the run budget"):
        _parse(raw)


def test_bad_prompt_label_fails() -> None:
    raw = _raw()
    raw["agents"]["reporting"]["prompts"] = ["reporting/summary"]
    with pytest.raises(AgentConfigError, match=r"area/name\.v1"):
        _parse(raw)


def test_unknown_field_fails() -> None:
    raw = _raw()
    raw["agents"]["research"]["allow_all_tools"] = True
    with pytest.raises(AgentConfigError, match="allow_all_tools"):
        _parse(raw)


def test_all_problems_reported_together() -> None:
    raw = _raw()
    raw["agents"]["research"]["tools"].append("send_email")
    del raw["agents"]["monitoring"]
    with pytest.raises(AgentConfigError) as excinfo:
        _parse(raw)
    assert "send_email" in str(excinfo.value)
    assert "monitoring" in str(excinfo.value)


def test_unreadable_file_fails(tmp_path: Path) -> None:
    with pytest.raises(AgentConfigError, match="can't read"):
        load_agents_config(
            tmp_path / "missing.yaml", tools=tool_catalog(), run_max_tokens=1, run_max_seconds=1
        )


def test_app_does_not_start_with_invalid_config(
    tmp_path: Path, app_factory: Callable[..., FastAPI]
) -> None:
    raw = _raw()
    raw["agents"]["research"]["tools"].append("send_email")
    bad = tmp_path / "agents.yaml"
    bad.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(AgentConfigError):
        app_factory(AGENT_CONFIG_PATH=str(bad))


def test_app_exposes_loaded_config(app: FastAPI) -> None:
    assert isinstance(app.state.agents_config, AgentsConfig)
