"""Composition root: builds the agent runtime from settings. The only place that wires
adapters into ports (ADR-000). Used by the app's lifespan and by integration tests."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field

import structlog

from financial_docs_copilot.adapters.auth.oidc import OidcTokenVerifier
from financial_docs_copilot.adapters.fixtures.json_fixtures import JsonFixtureSource
from financial_docs_copilot.adapters.llm.claude import ClaudeLLM
from financial_docs_copilot.adapters.llm.demo_script import (
    DEMO_MANIFEST_KEY,
    DEMO_PROVISION_PATH,
    demo_script,
)
from financial_docs_copilot.adapters.llm.extractive import ExtractiveLLM
from financial_docs_copilot.adapters.llm.scripted_mock import ScriptedMockLLM
from financial_docs_copilot.adapters.memory.conversation_store import InMemoryConversationStore
from financial_docs_copilot.adapters.memory.corpus_store import InMemoryCorpusStore
from financial_docs_copilot.adapters.memory.run_store import InMemoryRunStore
from financial_docs_copilot.adapters.parsing.html_text import HtmlParser
from financial_docs_copilot.adapters.parsing.ocr_tesseract import TesseractOcr
from financial_docs_copilot.adapters.parsing.pdf_layered import LayeredPdfParser
from financial_docs_copilot.adapters.parsing.pdf_text import PdfTextLayerParser
from financial_docs_copilot.adapters.persistence.conversation_store import SqlConversationStore
from financial_docs_copilot.adapters.persistence.corpus_store import SqlCorpusStore
from financial_docs_copilot.adapters.persistence.retrieval_index import (
    SqlRetrievalIndex,
    SqlRetrievalTraceStore,
)
from financial_docs_copilot.adapters.persistence.run_store import SqlRunStore
from financial_docs_copilot.adapters.retrieval.hash_embeddings import HashEmbeddings
from financial_docs_copilot.adapters.retrieval.memory_index import (
    InMemoryRetrievalIndex,
    InMemoryRetrievalTraceStore,
)
from financial_docs_copilot.adapters.storage.local_blob import LocalBlobStorage
from financial_docs_copilot.adapters.storage.s3_blob import S3BlobStorage
from financial_docs_copilot.agents.checkpointing import open_checkpointer
from financial_docs_copilot.agents.config import AgentsConfig
from financial_docs_copilot.agents.conversations import ConversationService
from financial_docs_copilot.agents.deps import AgentDeps, ResearchMode
from financial_docs_copilot.agents.events import RunEventBus
from financial_docs_copilot.agents.graph import build_graph
from financial_docs_copilot.agents.runner import Runner
from financial_docs_copilot.agents.tools.context import ToolDeps
from financial_docs_copilot.agents.tools.registry import ToolRegistry
from financial_docs_copilot.agents.tools.stubs import tool_catalog
from financial_docs_copilot.agents.tracing import Tracer
from financial_docs_copilot.core.clock import Clock
from financial_docs_copilot.core.config import (
    AuthMode,
    CheckpointerKind,
    EmbeddingProvider,
    LLMProvider,
    RerankerProvider,
    Settings,
    StorageBackend,
)
from financial_docs_copilot.core.ids import IdGenerator
from financial_docs_copilot.domain.retrieval import RetrievalConfig
from financial_docs_copilot.ports.blob_storage import BlobStorage
from financial_docs_copilot.ports.conversation_store import ConversationStore
from financial_docs_copilot.ports.corpus_reader import CorpusReader
from financial_docs_copilot.ports.corpus_store import CorpusStore, SyncAlreadyRunning
from financial_docs_copilot.ports.identity import TokenVerifier
from financial_docs_copilot.ports.llm import LLMProvider as LLMPort
from financial_docs_copilot.ports.retrieval import (
    Embeddings,
    Reranker,
    RetrievalIndex,
    RetrievalTraceStore,
)
from financial_docs_copilot.ports.run_recorder import RunRecorder
from financial_docs_copilot.ports.run_store import RunStore
from financial_docs_copilot.services.corpus_reader import KnowledgeCorpusReader
from financial_docs_copilot.services.corpus_sync_jobs import CorpusSyncService
from financial_docs_copilot.services.fixture_refs import (
    ManifestIds,
    ResolvingFixtureSource,
    UnknownReference,
)
from financial_docs_copilot.services.ingestion.manifest import ManifestError, load_manifest
from financial_docs_copilot.services.ingestion.sync import CorpusSync, Parsers
from financial_docs_copilot.services.prompts import PromptError, PromptLibrary
from financial_docs_copilot.services.retrieval.expansion import load_glossary
from financial_docs_copilot.services.retrieval.pipeline import RetrievalService

log = structlog.get_logger(__name__)


@dataclass(frozen=True)
class CorpusRuntime:
    store: CorpusStore
    reader: CorpusReader
    sync: CorpusSyncService
    retrieval: RetrievalService


@dataclass(frozen=True)
class Runtime:
    runner: Runner
    store: RunStore
    corpus: CorpusRuntime | None = None
    conversations: ConversationService | None = None
    # What `/health/ready` must check: only dependencies this configuration uses.
    checks: Mapping[str, Callable[[], Awaitable[bool]]] = field(default_factory=dict)


def build_storage(settings: Settings) -> BlobStorage:
    if settings.storage_backend is StorageBackend.S3:
        return S3BlobStorage.connect(settings.s3_bucket, settings.s3_region or None)
    return LocalBlobStorage(settings.storage_root)


def build_token_verifier(settings: Settings) -> TokenVerifier | None:
    """The OIDC verifier, or None with dev tokens (development/test only)."""
    if settings.auth_mode is not AuthMode.OIDC:
        return None
    return OidcTokenVerifier(
        issuer=settings.oidc_issuer,
        audience=settings.oidc_audience,
        tenant_claim=settings.oidc_tenant_claim,
        role_claim=settings.oidc_role_claim,
    )


async def open_corpus(
    settings: Settings,
    stack: AsyncExitStack,
    *,
    clock: Clock,
    ids: IdGenerator,
    audit: RunRecorder | None,
    storage: BlobStorage | None = None,
) -> CorpusRuntime:
    """Knowledge store (Postgres with CHECKPOINTER=postgres, else memory), blob storage,
    parsers and the sync service."""
    corpus_store: CorpusStore
    index: RetrievalIndex
    traces: RetrievalTraceStore
    if settings.checkpointer is CheckpointerKind.POSTGRES:
        url = settings.database_url.get_secret_value()
        sql = SqlCorpusStore.from_url(url)
        stack.push_async_callback(sql.aclose)
        corpus_store = sql
        sql_index = SqlRetrievalIndex.from_url(url)
        stack.push_async_callback(sql_index.aclose)
        index = sql_index
        traces = SqlRetrievalTraceStore(sql_index.engine)
    else:
        corpus_store = InMemoryCorpusStore()
        index = InMemoryRetrievalIndex()
        traces = InMemoryRetrievalTraceStore()
    retrieval = RetrievalService(
        corpus_store,
        index,
        ids,
        embeddings=build_embeddings(settings),
        reranker=build_reranker(settings),
        glossary=load_glossary(settings.glossary_path),
        traces=traces,
    )
    strategy = RetrievalConfig().strategy
    sync = CorpusSync(
        corpus_store,
        storage or build_storage(settings),
        build_parsers(),
        clock,
        settings.corpus_base_dir,
    )
    service = CorpusSyncService(
        corpus_store,
        sync,
        settings.corpus_manifest_path,
        clock=clock,
        ids=ids,
        audit=audit,
        # Index (and embed) once after each sync, not on someone's first search.
        after_sync=lambda: retrieval.indexer.ensure_indexed(strategy),
    )
    stack.push_async_callback(service.aclose)
    await service.recover()
    if settings.corpus_sync_on_startup and not await corpus_store.list_versions():
        try:
            job = await service.run_now(None)
            log.info("corpus_startup_sync", job_id=job.id, status=job.status.value)
        except SyncAlreadyRunning as exc:  # another worker is syncing: don't fail to boot
            log.info("corpus_startup_sync_skipped", running_job_id=exc.job_id)
    else:
        # A corpus kept from an earlier run (Postgres): index anything new, e.g. after the
        # embedding model changed. Quick when nothing is missing.
        added = await retrieval.indexer.ensure_indexed(strategy)
        log.info("retrieval_index_ready", units_added=added)
    return CorpusRuntime(corpus_store, KnowledgeCorpusReader(corpus_store), service, retrieval)


def build_embeddings(settings: Settings) -> Embeddings:
    """Hash embeddings offline (default, CI); sentence-transformers locally (ADR-019)."""
    if settings.embedding_provider is EmbeddingProvider.MOCK:
        return HashEmbeddings()
    if settings.embedding_provider is EmbeddingProvider.LOCAL:
        from financial_docs_copilot.adapters.retrieval.local_models import (
            DEFAULT_EMBEDDING_MODEL,
            SentenceTransformerEmbeddings,
        )

        return SentenceTransformerEmbeddings(settings.embedding_model or DEFAULT_EMBEDDING_MODEL)
    msg = f"embedding provider {settings.embedding_provider.value!r} is not implemented"
    raise NotImplementedError(msg)


def build_reranker(settings: Settings) -> Reranker | None:
    if settings.reranker_provider is RerankerProvider.NONE:
        return None
    from financial_docs_copilot.adapters.retrieval.local_models import (
        DEFAULT_RERANKER_MODEL,
        CrossEncoderReranker,
    )

    return CrossEncoderReranker(settings.reranker_model or DEFAULT_RERANKER_MODEL)


def build_parsers() -> Parsers:
    """PDF (text layer, OCR fallback when Tesseract is installed) and HTML parsers (ADR-015)."""
    ocr = TesseractOcr.detect()
    if ocr is None:
        log.warning(
            "ocr_unavailable",
            detail="tesseract (with 'eng' data) not found; pages without a text layer stay "
            "empty and are listed for review",
        )
    pdf = LayeredPdfParser(PdfTextLayerParser(), ocr)
    return Parsers(pdf=pdf, html=HtmlParser(), ocr=pdf.ocr_identity)


def _manifest_ids(settings: Settings) -> ManifestIds:
    """IDs the configured manifest's sync produces, for placeholder data and the demo script."""
    try:
        return ManifestIds(load_manifest(settings.corpus_manifest_path))
    except ManifestError as exc:
        log.warning("corpus_manifest_unreadable", error=str(exc))
        return ManifestIds(None)


def _scripted(manifest_ids: ManifestIds) -> LLMPort:
    try:
        cited = manifest_ids.provision(DEMO_MANIFEST_KEY, DEMO_PROVISION_PATH)
    except UnknownReference:
        log.warning("demo_script_unavailable", reason="manifest lacks the demo instrument")
        return ScriptedMockLLM([])
    return ScriptedMockLLM(demo_script(cited))


# Providers that send text outside this deployment (THREAT_MODEL T7).
HOSTED_PROVIDERS = frozenset({LLMProvider.ANTHROPIC, LLMProvider.OPENAI})
# Agents whose real prompts exist. The others' prompts arrive in M5 to M8.
PROMPTED_AGENTS = ("supervisor", "research")
POLICY_TOOLS = frozenset(
    {"search_policy", "get_policy", "get_policy_section", "compare_thresholds"}
)


def load_prompts(settings: Settings, config: AgentsConfig) -> PromptLibrary:
    """All prompt files, checked at startup: a missing one stops the app, not a user's question."""
    library = PromptLibrary.load(settings.prompts_path)
    needed = {label for name in PROMPTED_AGENTS for label in config.agent(name).prompts}
    if missing := sorted(needed - library.labels):
        msg = f"prompt files missing from {settings.prompts_path}: {', '.join(missing)}"
        raise PromptError(msg)
    return library


def without_policy_tools(config: AgentsConfig) -> AgentsConfig:
    """Internal policy text may reach a hosted model only if the tenant opted in (T7). There is
    no opt-in yet, so with a hosted model no agent holds a tool that reads policy text."""
    agents = {
        name: spec.model_copy(update={"tools": [t for t in spec.tools if t not in POLICY_TOOLS]})
        for name, spec in config.agents.items()
    }
    return config.model_copy(update={"agents": agents})


def _llm(
    settings: Settings, manifest_ids: ManifestIds, prompts: PromptLibrary, stack: AsyncExitStack
) -> LLMPort:
    match settings.llm_provider:
        case LLMProvider.MOCK:
            return _scripted(manifest_ids)
        case LLMProvider.EXTRACTIVE:
            return ExtractiveLLM(fallback=_scripted(manifest_ids))
        case LLMProvider.ANTHROPIC:
            claude = ClaudeLLM.connect(
                settings.llm_api_key.get_secret_value(), settings.llm_model, prompts
            )
            stack.push_async_callback(claude.aclose)
            return claude
        case other:
            msg = (
                f"LLM_PROVIDER={other.value} has no adapter yet; use mock, extractive or anthropic"
            )
            raise NotImplementedError(msg)


@asynccontextmanager
async def open_runtime(
    settings: Settings,
    config: AgentsConfig,
    *,
    clock: Clock,
    ids: IdGenerator,
    llm: LLMPort | None = None,
    research_mode: ResearchMode = "corrective",
) -> AsyncIterator[Runtime]:
    prompts = load_prompts(settings, config)
    if settings.llm_provider in HOSTED_PROVIDERS:
        config = without_policy_tools(config)
    async with AsyncExitStack() as stack:
        conversation_store: ConversationStore
        url = settings.database_url.get_secret_value()
        store: RunStore
        storage = build_storage(settings)
        checks: dict[str, Callable[[], Awaitable[bool]]] = {
            "storage": lambda: asyncio.to_thread(storage.ready)
        }
        if settings.checkpointer is CheckpointerKind.POSTGRES:
            sql_store = SqlRunStore.from_url(url)
            stack.push_async_callback(sql_store.aclose)
            store = sql_store
            conversation_store = SqlConversationStore(sql_store.engine)
            checks["database"] = sql_store.ready
        else:
            store = InMemoryRunStore()
            conversation_store = InMemoryConversationStore()
        checkpointer = await stack.enter_async_context(
            open_checkpointer(settings.checkpointer.value, url)
        )

        corpus = await open_corpus(
            settings, stack, clock=clock, ids=ids, audit=store, storage=storage
        )
        manifest_ids = _manifest_ids(settings)
        tracer = Tracer(store, clock, ids)
        registry = ToolRegistry(
            tool_catalog().values(),
            config,
            tracer=tracer,
            deps=ToolDeps(
                fixtures=ResolvingFixtureSource(
                    JsonFixtureSource(settings.tool_fixtures_path), manifest_ids
                ),
                corpus=corpus.reader,
                retrieval=corpus.retrieval,
            ),
        )
        deps = AgentDeps(
            config=config,
            registry=registry,
            tracer=tracer,
            llm=llm or _llm(settings, manifest_ids, prompts, stack),
            clock=clock,
            corpus=corpus.reader,
            segregation_of_duties=settings.segregation_of_duties,
            prompts=prompts,
            research_mode=research_mode,
        )
        runner = Runner(
            build_graph(deps, checkpointer),
            store,
            tracer,
            clock=clock,
            ids=ids,
            events=RunEventBus(),
            segregation_of_duties=settings.segregation_of_duties,
        )
        stack.push_async_callback(runner.aclose)
        await runner.recover()
        yield Runtime(
            runner=runner,
            store=store,
            corpus=corpus,
            conversations=ConversationService(conversation_store, runner, clock, ids),
            checks=checks,
        )
