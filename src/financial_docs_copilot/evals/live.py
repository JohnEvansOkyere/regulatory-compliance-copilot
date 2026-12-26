"""A small PAID trial: the synthetic questions answered by a real model, with a hard spending cap.

Usage:
    uv run python -m financial_docs_copilot.evals.live --max-usd 5 [--limit 3] [--model ID]

Not part of `make eval` or CI. Only synthetic regulations and questions are sent, never the
`test` split, and no policy-reading tool is available (T7). The cap is checked before every model
call and after every turn; calls already under way (up to four) can go over it by their own cost.
Every answer is written out next to its quotes, because whether a claim *means* what its quote
says has to be read by a person.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import tempfile
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import structlog

from financial_docs_copilot.adapters.llm.claude import DEFAULT_MODEL, PRICES, ClaudeLLM
from financial_docs_copilot.agents.config import load_agents_config
from financial_docs_copilot.agents.tools.stubs import tool_catalog
from financial_docs_copilot.bootstrap import Runtime, without_policy_tools
from financial_docs_copilot.core.config import Settings
from financial_docs_copilot.domain.evidence import AnswerDraft
from financial_docs_copilot.evals.__main__ import ROOT, _git_commit
from financial_docs_copilot.evals.answer_suite import Scored, Span, score, summarise
from financial_docs_copilot.evals.answers import DEFAULT_AS_OF, runtime
from financial_docs_copilot.evals.datasets import EvalExample, load_dataset
from financial_docs_copilot.evals.hostile import write_corpus
from financial_docs_copilot.ports.corpus_reader import CorpusReader
from financial_docs_copilot.ports.llm import (
    LLMProvider,
    LLMUsage,
    StructuredRequest,
    StructuredResponse,
    ToolExecutor,
    ToolLoopRequest,
    ToolLoopResponse,
    TurnHook,
)
from financial_docs_copilot.services.prompts import PromptLibrary


class SpendingCapReached(Exception):
    pass


class CappedLLM:
    """Counts what every call cost and refuses to start another once the cap is reached."""

    def __init__(self, inner: LLMProvider, max_usd: float) -> None:
        self._inner = inner
        self._cap = round(max_usd * 1_000_000)
        self.spent_micros = 0

    def exhausted(self) -> bool:
        """A method, not a property, so type checkers re-read it after every await."""
        return self.spent_micros >= self._cap

    def _check(self) -> None:
        if self.exhausted():
            raise SpendingCapReached

    async def generate_structured(self, request: StructuredRequest) -> StructuredResponse:
        self._check()
        response = await self._inner.generate_structured(request)
        self.spent_micros += response.usage.cost_usd_micros
        return response

    async def tool_loop(
        self, request: ToolLoopRequest, execute: ToolExecutor, on_turn: TurnHook
    ) -> ToolLoopResponse:
        self._check()

        async def counted(usage: LLMUsage, output: str | None) -> bool:
            self.spent_micros += usage.cost_usd_micros
            return await on_turn(usage, output) and not self.exhausted()

        return await self._inner.tool_loop(request, execute, counted)


def questions(limit: int | None) -> tuple[list[EvalExample], list[EvalExample]]:
    """(on the plain synthetic corpus, on the corpus with hostile documents)."""
    folder = ROOT / "evals" / "datasets"
    chosen = [
        *load_dataset(folder, "reg_qa.v1", ("dev",)).examples,
        *load_dataset(folder, "reg_qa_adversarial.v1", ("dev",)).examples,
    ]
    plain = [e for e in chosen if e.corpus == "synthetic_regulator"]
    hostile = [e for e in chosen if e.corpus == "synthetic_hostile"]
    return (plain, hostile) if limit is None else (plain[:limit], [])


def _record(r: Scored, answer: AnswerDraft) -> dict[str, Any]:
    return {
        "id": r.example.id,
        "category": r.example.category,
        "question": r.example.question,
        "expected": r.example.expected_behavior,
        "expected_points": list(r.example.gold_answer_points),
        "gold": list(r.example.gold_provisions),
        "got": r.status,
        "reason": r.reason,
        "as_expected": r.behaviour_ok,
        "citation_recall": r.recall,
        "short_answer": answer.short_answer,
        "claims": [
            {"text": c.statement, "kind": c.kind, "quotes": [q.quote for q in c.citations]}
            for c in answer.claims
        ],
        "cited": list(r.cited),
        "violations": {k: v for k, v in r.violations.items() if v},
        "cost_usd": r.cost_usd_micros / 1_000_000,
        "latency_s": round(r.latency_ms / 1000, 1),
    }


async def trial(
    llm: CappedLLM, limit: int | None, *, concurrency: int = 4
) -> tuple[list[Scored], list[dict[str, Any]]]:
    agents = without_policy_tools(
        load_agents_config(
            ROOT / "config" / "agents.yaml",
            tools=tool_catalog(),
            run_max_tokens=200_000,
            run_max_seconds=900,
        )
    )
    scored: list[Scored] = []
    records: list[dict[str, Any]] = []
    plain, hostile = questions(limit)
    with tempfile.TemporaryDirectory(prefix="eval-live-") as tmp:
        target = Path(tmp) / "corpus"
        with_hostile = write_corpus(ROOT, target, injected=True)
        synthetic = ROOT / "tests/fixtures/synthetic_regulator/manifest.yaml"
        for manifest, examples in ((synthetic, plain), (with_hostile, hostile)):
            if not examples:
                continue
            async with runtime(target, manifest, agents, mode="corrective", llm=llm) as rt:
                if rt.corpus is None:
                    msg = "the runtime has no corpus"
                    raise RuntimeError(msg)
                store = rt.corpus.store
                keys = {v.id: v.manifest_key for v in await store.list_versions()}
                spans = {
                    f"{key}#{p.path}": Span(version, p.char_start, p.subtree_char_end)
                    for version, key in keys.items()
                    for p in await store.provisions(version)
                }
                gate = asyncio.Semaphore(concurrency)

                async def ask(
                    example: EvalExample,
                    rt: Runtime = rt,
                    reader: CorpusReader = rt.corpus.reader,
                    gate: asyncio.Semaphore = gate,
                    keys: dict[str, str] = keys,
                    spans: dict[str, Span] = spans,
                ) -> tuple[Scored, AnswerDraft] | None:
                    async with gate:
                        if llm.exhausted():
                            return None
                        result, answer = await score(
                            example,
                            rt.runner,
                            reader,
                            agents,
                            keys,
                            spans,
                            run_key=f"live-{example.id}",
                            default_as_of=DEFAULT_AS_OF,
                        )
                        if llm.exhausted():
                            return None  # may have been cut short by the cap: not a fair result
                        print(
                            f"[live] {example.id}: {result.status}"
                            f"{'' if result.behaviour_ok else ' (NOT as expected)'}"
                            f", total ${llm.spent_micros / 1_000_000:.3f}",
                            flush=True,
                        )
                        return result, answer

                for done in await asyncio.gather(*(ask(e) for e in examples)):
                    if done is not None:
                        scored.append(done[0])
                        records.append(_record(*done))
    return scored, records


async def run(args: argparse.Namespace) -> int:
    if args.model not in PRICES:
        print(f"[live] no list price for {args.model}: the cap couldn't be enforced", flush=True)
        return 2
    claude = ClaudeLLM.connect(
        Settings().llm_api_key.get_secret_value(),
        args.model,
        PromptLibrary.load(ROOT / "prompts"),
    )
    llm = CappedLLM(claude, args.max_usd)
    try:
        scored, records = await trial(llm, args.limit)
    finally:
        await claude.aclose()
    asked = sum(len(part) for part in questions(args.limit))
    report = {
        "generated_on": datetime.now(UTC).date().isoformat(),
        "git_commit": _git_commit(),
        "model": args.model,
        "cap_usd": args.max_usd,
        "spent_usd_estimate": llm.spent_micros / 1_000_000,
        "asked": asked,
        "completed": len(records),
        "summary": summarise(scored, resamples=1000, seed=20261222, confidence=0.95)
        if scored
        else {},
        "answers": records,
    }
    out: Path = args.out
    out.mkdir(parents=True, exist_ok=True)  # noqa: ASYNC240 - batch CLI
    path = out / f"{report['generated_on']}_answers_live.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        f"[live] {len(records)} of {asked} questions, about ${llm.spent_micros / 1_000_000:.3f} "
        f"spent (cap ${args.max_usd:.2f}). Answers: {path}",
        flush=True,
    )
    return 0 if len(records) == asked else 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Paid trial of a real model (synthetic data only)")
    parser.add_argument("--max-usd", type=float, required=True, help="stop at this estimated spend")
    parser.add_argument("--limit", type=int, default=None, help="only the first N questions")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--out", type=Path, default=ROOT / "evals" / "reports")
    structlog.configure(wrapper_class=structlog.make_filtering_bound_logger(logging.ERROR))
    return asyncio.run(run(parser.parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
