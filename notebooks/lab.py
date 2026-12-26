"""Shared set-up for the learning notebooks.

It starts the project's real code (`bootstrap.open_runtime`) in a safe practice mode: everything
in memory, the fictional "Examplia" regulator, no `.env`, no API key, no internet, no cost.
Nothing here is used by the app itself.
"""

from __future__ import annotations

import os
import tempfile
import warnings
from collections.abc import AsyncIterator, Iterable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pandas as pd
from IPython.display import display

from financial_docs_copilot.agents.config import AgentsConfig, load_agents_config
from financial_docs_copilot.agents.tools.stubs import tool_catalog
from financial_docs_copilot.bootstrap import CorpusRuntime, Runtime, open_runtime
from financial_docs_copilot.core.clock import SystemClock
from financial_docs_copilot.core.config import Settings
from financial_docs_copilot.core.ids import UuidGenerator
from financial_docs_copilot.core.logging import configure_logging
from financial_docs_copilot.domain.access import Principal, Role
from financial_docs_copilot.domain.corpus import Provision
from financial_docs_copilot.main import create_app
from financial_docs_copilot.ports.llm import LLMProvider

os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
os.environ.setdefault("HF_HUB_VERBOSITY", "error")
warnings.filterwarnings("ignore", message="IProgress not found")

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)  # the project's settings use paths relative to its top folder
pd.set_option("display.max_colwidth", 110)

# Practice users. Tenant A and tenant B are two different (fictional) institutions.
ANALYST = Principal(tenant_id="tenant-a", user_id="ama-analyst", role=Role.ANALYST)
OFFICER = Principal(tenant_id="tenant-a", user_id="kofi-officer", role=Role.COMPLIANCE_OFFICER)
OTHER_BANK = Principal(tenant_id="tenant-b", user_id="esi-officer", role=Role.COMPLIANCE_OFFICER)


def practice_settings(**changes: Any) -> Settings:
    """Settings that never read `.env` and never touch a database or a paid service."""
    values: dict[str, Any] = {
        "app_env": "test",
        "log_level": "ERROR",
        "storage_root": Path(tempfile.gettempdir()) / "regcomply-notebooks",
        "storage_backend": "local",
        "auth_mode": "dev_tokens",
        "segregation_of_duties": True,
        "llm_provider": "mock",
        "embedding_provider": "mock",
        "reranker_provider": "none",
        "checkpointer": "memory",
        "corpus_manifest_path": Path("tests/fixtures/synthetic_regulator/manifest.yaml"),
        "corpus_base_dir": Path(),
        "corpus_sync_on_startup": True,
        "source_fetch_enabled": False,
    }
    return Settings(_env_file=None, **(values | changes))  # type: ignore[call-arg]


@dataclass
class Lab:
    settings: Settings
    config: AgentsConfig
    runtime: Runtime
    corpus: CorpusRuntime

    async def provision(self, manifest_key: str, path: str) -> Provision:
        """The stored provision at `path` of e.g. 'syn-aml@2026'."""
        for record in await self.corpus.store.list_versions():
            if record.manifest_key == manifest_key:
                for p in await self.corpus.store.provisions(record.id):
                    if p.path == path:
                        return p
        msg = f"{manifest_key} has no provision {path!r}"
        raise LookupError(msg)


async def open_lab(llm: LLMProvider | None = None, **changes: Any) -> Lab:
    """Start the real runtime in practice mode. It lives until the notebook's kernel stops."""
    settings = practice_settings(**changes)
    configure_logging(settings)
    config = load_agents_config(
        settings.agent_config_path,
        tools=tool_catalog(),
        run_max_tokens=settings.run_max_tokens,
        run_max_seconds=settings.run_max_seconds,
    )
    opened = open_runtime(settings, config, clock=SystemClock(), ids=UuidGenerator(), llm=llm)
    runtime = await opened.__aenter__()
    _KEEP_OPEN.append(opened)  # otherwise Python would close it when this function returns
    if runtime.corpus is None:
        msg = "the corpus did not load"
        raise RuntimeError(msg)
    return Lab(settings, config, runtime, runtime.corpus)


_KEEP_OPEN: list[object] = []


@asynccontextmanager
async def web_app(**changes: Any) -> AsyncIterator[httpx.AsyncClient]:
    """The real web app, called directly in memory: no port is opened."""
    app = create_app(practice_settings(**changes))
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://lab") as client:
            yield client


def table(rows: Iterable[Mapping[str, object]]) -> None:
    """Show rows as a table."""
    frame = pd.DataFrame(list(rows))
    # escape: document text and "<redacted …>" markers are shown as text, never as HTML
    styled = frame.style.hide(axis="index").format(escape="html", precision=3)
    display(styled.set_properties(**{"text-align": "left"}))


def check(what: str, ok: bool) -> None:
    """Print a tick, or stop the notebook: the explanation above would no longer be true."""
    if not ok:
        msg = f"This is not true any more: {what}"
        raise AssertionError(msg)
    print(f"✅ {what}")


def one_line(text: str) -> str:
    return " ".join(text.split())


__all__ = [
    "ANALYST",
    "OFFICER",
    "OTHER_BANK",
    "ROOT",
    "Lab",
    "check",
    "date",
    "one_line",
    "open_lab",
    "practice_settings",
    "table",
    "web_app",
]
