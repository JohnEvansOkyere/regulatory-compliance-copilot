"""Architecture fitness tests.

These encode rules from AGENTS.md and docs/ARCHITECTURE.md as executable checks so that
neither humans nor coding agents can silently erode the layering. They pass vacuously while
a layer does not exist yet and start biting as soon as it does.

If a rule here blocks a legitimate change, update docs/ARCHITECTURE.md and add an ADR in
docs/DECISIONS.md *before* relaxing the test.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

PKG = Path(__file__).resolve().parents[2] / "src" / "financial_docs_copilot"

# Vendor / infrastructure libraries that must stay behind adapters.
VENDOR_MODULES = {
    "fastapi",
    "starlette",
    "sqlalchemy",
    "alembic",
    "psycopg",
    "redis",
    "celery",
    "anthropic",
    "openai",
    "langchain",
    "langchain_core",
    "langgraph",
    "llama_index",
    "sentence_transformers",
    "docling",
    "pytesseract",
    "fitz",
    "pypdf",
    "qdrant_client",
    "boto3",
    "botocore",
    "jwt",
}

# layer -> package prefixes it must NOT import
FORBIDDEN: dict[str, set[str]] = {
    # Pure domain: no frameworks, no vendors, no outer layers.
    "domain": VENDOR_MODULES
    | {
        "financial_docs_copilot.api",
        "financial_docs_copilot.services",
        "financial_docs_copilot.adapters",
        "financial_docs_copilot.agents",
    },
    # Services orchestrate domain + ports; no vendors, no agent framework, no HTTP.
    "services": VENDOR_MODULES | {"financial_docs_copilot.api", "financial_docs_copilot.agents"},
    # Agents (LangGraph runtime) may use langgraph/langchain_core, services, ports, domain,
    # but never vendor LLM SDKs, DB drivers, or the HTTP layer (ADR-004).
    "agents": (VENDOR_MODULES - {"langgraph", "langchain_core"})
    | {"financial_docs_copilot.api", "financial_docs_copilot.adapters"},
    # Adapters implement ports; they must not reach up into the API layer.
    "adapters": {
        "financial_docs_copilot.api",
        "financial_docs_copilot.agents",
        "fastapi",
        "starlette",
    },
}


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module)
    return names


def _violations(layer: str) -> list[str]:
    root = PKG / layer
    if not root.exists():
        return []
    found = []
    for file in sorted(root.rglob("*.py")):
        for name in _imports(file):
            for banned in FORBIDDEN[layer]:
                if name == banned or name.startswith(banned + "."):
                    found.append(f"{file.relative_to(PKG.parent)} imports {name}")
    return found


@pytest.mark.parametrize("layer", sorted(FORBIDDEN))
def test_layer_does_not_import_forbidden_modules(layer: str) -> None:
    assert _violations(layer) == []


AGENT_FRAMEWORKS = ("langgraph", "langchain_core")


def test_m1_at10_agent_framework_only_under_agents() -> None:
    """LangGraph and langchain-core are imported only in `agents/` (ADR-004). Together with the
    `agents` rule above, agents never import vendor LLM SDKs, DB drivers, or HTTP."""
    found = []
    for file in sorted(PKG.rglob("*.py")):
        if (PKG / "agents") in file.parents:
            continue
        for name in _imports(file):
            if any(name == fw or name.startswith(fw + ".") for fw in AGENT_FRAMEWORKS):
                found.append(f"{file.relative_to(PKG.parent)} imports {name}")
    assert found == []


def test_package_imports() -> None:
    import financial_docs_copilot

    assert financial_docs_copilot.__version__


def test_no_real_env_file_tracked() -> None:
    """A real .env must never be part of the source tree that agents package or publish."""
    gitignore = (PKG.parents[1] / ".gitignore").read_text(encoding="utf-8")
    assert ".env" in gitignore.splitlines()
