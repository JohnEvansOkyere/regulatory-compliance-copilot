"""`make eval`: run the retrieval suite, write the report, apply the gates.

Usage:
    uv run python -m financial_docs_copilot.evals [--profile mock|local] [--index memory|postgres]
        [--config config/evals/retrieval.yaml] [--out evals/reports] [--update-baseline]

Profiles:
* `mock` (default, CI, offline): hash embeddings + word-overlap reranker, in-memory index.
* `local`: bge-small-en-v1.5 + ms-marco MiniLM cross-encoder (`make setup-embeddings`; the
  models download from Hugging Face on first use, then run offline). The published report.

`--index postgres` runs on a temporary database (created, migrated with Alembic and dropped)
on the server in DATABASE_URL (default: the compose database on port 5433).

Exit code: 0 when every hard gate and the regression gate pass; 1 otherwise. The baseline is
`evals/baselines/retrieval.<profile>.json`; `--update-baseline` rewrites it (only when the
hard gates pass) and is meant to be committed with the change that explains it.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import subprocess
import sys
import uuid
from collections import defaultdict
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from financial_docs_copilot.adapters.retrieval.hash_embeddings import HashEmbeddings
from financial_docs_copilot.adapters.retrieval.memory_index import InMemoryRetrievalIndex
from financial_docs_copilot.adapters.retrieval.overlap_reranker import OverlapReranker
from financial_docs_copilot.core.ids import SequentialIdGenerator
from financial_docs_copilot.evals.corpora import EvalCorpus, Skipped, build_corpus
from financial_docs_copilot.evals.datasets import Dataset, load_dataset
from financial_docs_copilot.evals.report import render_markdown, summary_json
from financial_docs_copilot.evals.retrieval_suite import (
    CorpusResult,
    RegressionFinding,
    Variant,
    by_split,
    compare_to_baseline,
    grid,
    run_corpus,
    summarise,
)
from financial_docs_copilot.ports.retrieval import Embeddings, Reranker, RetrievalIndex
from financial_docs_copilot.services.retrieval.expansion import load_glossary
from financial_docs_copilot.services.retrieval.pipeline import RetrievalService

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DB = "postgresql+psycopg://postgres:postgres@localhost:5433/financial_docs"


def _models(profile: str) -> tuple[Embeddings, Reranker]:
    if profile == "mock":
        return HashEmbeddings(), OverlapReranker()
    from financial_docs_copilot.adapters.retrieval.local_models import (
        CrossEncoderReranker,
        SentenceTransformerEmbeddings,
    )

    return SentenceTransformerEmbeddings(), CrossEncoderReranker()


@contextmanager
def _temporary_database() -> Iterator[str]:
    import psycopg

    base = os.environ.get("DATABASE_URL", DEFAULT_DB)
    admin_url = base.replace("postgresql+psycopg://", "postgresql://", 1)
    name = f"regcomply_eval_{uuid.uuid4().hex[:8]}"
    head, _, _ = base.rpartition("/")
    with psycopg.connect(admin_url, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{name}"')
    url = f"{head}/{name}"
    try:
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=ROOT,
            env={**os.environ, "DATABASE_URL": url},
            check=True,
            capture_output=True,
        )
        yield url
    finally:
        with psycopg.connect(admin_url, autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


@asynccontextmanager
async def _index_factory(kind: str) -> AsyncIterator[Any]:
    """Yields a callable returning the index for one corpus (one database for all of them:
    row ids come from content hashes, and every query is scoped by version)."""
    if kind == "memory":
        yield InMemoryRetrievalIndex
        return
    from financial_docs_copilot.adapters.persistence.retrieval_index import (
        SqlRetrievalIndex,
    )

    with _temporary_database() as url:
        index = SqlRetrievalIndex.from_url(url)
        try:
            yield lambda: index
        finally:
            await index.aclose()


def _git_commit() -> str:
    try:
        sha = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],  # noqa: S607
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        dirty = subprocess.run(
            [  # noqa: S607 - the eval's own outputs don't change what is measured
                "git",
                "status",
                "--porcelain",
                "--untracked-files=no",
                "--",
                ".",
                ":!evals/reports",
                ":!evals/baselines",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return f"{sha}{' (uncommitted changes)' if dirty else ''}"


def _failure_cases(
    results: dict[str, CorpusResult], primary: str, dataset: Dataset, limit: int
) -> list[dict[str, Any]]:
    examples = {e.id: e for e in dataset.examples}
    candidates = []
    for corpus, cr in results.items():
        vr = cr.variants.get(primary)
        if vr is None:
            continue
        for q in vr.questions:
            r5 = q.values["recall@5"]
            if r5 is not None and r5 < 1:
                candidates.append(
                    (q.split != "dev", r5, q.values["mrr"] or 0.0, q.example_id, corpus, q)
                )
    candidates.sort(key=lambda c: c[:4])
    out = []
    for _, r5, mrr, qid, corpus, q in candidates[:limit]:
        ex = examples[qid]
        out.append(
            {
                "id": qid,
                "corpus": corpus,
                "split": ex.split,
                "category": ex.category,
                "as_of": ex.as_of_date.isoformat() if ex.as_of_date else None,
                "question": ex.question,
                "gold": list(ex.gold_provisions),
                "recall@5": round(r5, 4),
                "mrr": round(mrr, 4),
                "top": [
                    {"rank": t.rank, "provision": t.provision_key, "heading": t.heading}
                    for t in q.top
                ],
            }
        )
    return out


async def run(args: argparse.Namespace) -> int:
    config_path: Path = args.config
    config_text = config_path.read_text(encoding="utf-8")  # noqa: ASYNC240 - batch CLI
    config: dict[str, Any] = yaml.safe_load(config_text)
    dataset = load_dataset(ROOT / "evals" / "datasets", config["dataset"], tuple(config["splits"]))
    variants = grid(config["grid"])
    primary = Variant.parse(config["primary"])
    if primary not in variants:
        variants.append(primary)
    boot = config["bootstrap"]
    embeddings, reranker = _models(args.profile)
    glossary = load_glossary(ROOT / "config" / "glossary.yaml")
    today = datetime.now(UTC).date()

    results: dict[str, CorpusResult] = {}
    corpora: dict[str, EvalCorpus] = {}
    skipped: dict[str, str] = {}
    async with _index_factory(args.index) as make_index:
        for name in config["corpora"]:
            print(f"[eval] building corpus {name} …", flush=True)
            built = await build_corpus(name, ROOT)
            if isinstance(built, Skipped):
                skipped[name] = built.reason
                print(f"[eval] {name} skipped: {built.reason}", flush=True)
                continue
            examples = [e for e in dataset.examples if e.corpus == name]
            if not examples:
                skipped[name] = "no dataset questions for this corpus"
                continue
            corpora[name] = built
            index: RetrievalIndex = make_index()
            service = RetrievalService(
                built.store,
                index,
                SequentialIdGenerator("eval"),
                embeddings=embeddings,
                reranker=reranker,
                glossary=glossary,
            )
            print(
                f"[eval] {name}: {len(examples)} questions x {len(variants)} configurations …",
                flush=True,
            )
            results[name] = await run_corpus(
                built,
                service,
                index,
                examples,
                variants,
                top_k=int(config["top_k"]),
                default_as_of=config["default_as_of"],
                has_embeddings=True,
                has_reranker=True,
            )

    summaries: dict[str, dict[str, dict[str, Any]]] = {}
    categories: dict[str, dict[str, dict[str, tuple[int, float | None]]]] = {}
    out_of_force = cross_tenant = checked = wrong_version = 0
    skipped_variants: dict[str, str] = {}
    for corpus, cr in results.items():
        summaries[corpus] = defaultdict(dict)
        skipped_variants |= {f"{corpus}: {k}": v for k, v in cr.skipped_variants.items()}
        for key, vr in cr.variants.items():
            out_of_force += vr.out_of_force
            cross_tenant += vr.cross_tenant
            wrong_version += vr.wrong_version
            checked += vr.items_checked
            for split, questions in sorted(by_split(vr).items()):
                # Test is scored for the frozen primary only: alternatives are compared on dev,
                # so test stays unseen for them (never tune on test).
                if split == "test" and key != primary.key:
                    continue
                s = summarise(
                    questions,
                    resamples=boot["resamples"],
                    seed=boot["seed"],
                    confidence=boot["confidence"],
                )
                summaries[corpus][split][key] = summary_json(s)
                if key == primary.key:
                    cats: dict[str, list[float]] = defaultdict(list)
                    for q in questions:
                        if (v := q.values["recall@5"]) is not None:
                            cats[q.category].append(v)
                    categories.setdefault(corpus, {})[split] = {
                        c: (len(vs), round(sum(vs) / len(vs), 4)) for c, vs in cats.items()
                    }
        summaries[corpus] = dict(sorted(summaries[corpus].items()))

    report: dict[str, Any] = {
        "suite": config["suite"],
        "generated_on": today.isoformat(),
        "profile": args.profile,
        "index": args.index,
        "git_commit": _git_commit(),
        "config": {
            "path": str(config_path.resolve().relative_to(ROOT)),  # noqa: ASYNC240 - batch CLI
            "sha256": hashlib.sha256(config_text.encode()).hexdigest(),
            "top_k": config["top_k"],
            "primary_key": primary.key,
            "bootstrap": boot,
            "regression": config["regression"],
        },
        "dataset": {
            "name": dataset.name,
            "files": dataset.files,
            "counts": {
                split: {
                    c: sum(1 for e in dataset.examples if e.split == split and e.corpus == c)
                    for c in config["corpora"]
                }
                for split in config["splits"]
            },
        },
        "corpora": {
            name: {
                "manifest_sha256": c.manifest_sha256,
                "pipelines": list(c.pipeline_versions),
                "assumption": c.assumption,
                "versions": len(c.keys),
                "provisions": len(c.paths),
            }
            for name, c in corpora.items()
        },
        "skipped_corpora": skipped,
        "models": {
            "embedding": embeddings.model_id,
            "reranker": reranker.model_id,
            "glossary": glossary.version,
        },
        "results": summaries,
        "categories": categories,
        "skipped_variants": skipped_variants,
        "failure_cases": _failure_cases(
            results, primary.key, dataset, int(config["failure_cases"])
        ),
    }

    baseline_path = ROOT / "evals" / "baselines" / f"retrieval.{args.profile}.json"
    regression = config["regression"]
    hard_pass = out_of_force == 0 and cross_tenant == 0 and wrong_version == 0
    drops: list[RegressionFinding] = []
    notes: list[str] = []
    compared_to = None
    if baseline_path.exists() and not args.update_baseline:
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
        drops, notes = compare_to_baseline(
            report, baseline, metrics=regression["metrics"], max_drop=regression["max_drop"]
        )
        compared_to = str(baseline_path.relative_to(ROOT))
    elif not args.update_baseline:
        notes.append(
            f"no baseline at {baseline_path.relative_to(ROOT)}: run with --update-baseline"
        )
    regression_pass = (
        compared_to is not None and not drops and not any("not comparable" in n for n in notes)
    )
    if args.update_baseline:
        regression_pass = True
        notes.append("baseline rewritten by this run (--update-baseline)")
    report["gates"] = {
        "out_of_force": out_of_force,
        "items_checked": checked,
        "cross_tenant": cross_tenant,
        "wrong_version": wrong_version,
        "hard_pass": hard_pass,
        "regression": {
            "compared_to": compared_to,
            "max_drop": regression["max_drop"],
            "drops": [
                {
                    "corpus": d.corpus,
                    "split": d.split,
                    "variant": d.variant,
                    "metric": d.metric,
                    "baseline": d.baseline,
                    "current": d.current,
                }
                for d in drops
            ],
            "notes": notes,
            "pass": regression_pass,
        },
    }

    out_dir: Path = args.out
    out_dir.mkdir(parents=True, exist_ok=True)  # noqa: ASYNC240 - batch CLI
    stem = out_dir / f"{today.isoformat()}_retrieval_{args.profile}"
    payload = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    stem.with_suffix(".json").write_text(payload, encoding="utf-8")
    stem.with_suffix(".md").write_text(render_markdown(report), encoding="utf-8")
    if args.update_baseline:
        if not hard_pass:
            print("[eval] hard gates failed: baseline NOT updated", flush=True)
        else:
            baseline_path.parent.mkdir(parents=True, exist_ok=True)
            baseline_path.write_text(payload, encoding="utf-8")
            print(f"[eval] baseline written: {baseline_path.relative_to(ROOT)}", flush=True)

    print(f"[eval] report: {stem.with_suffix('.md')}", flush=True)
    print(
        f"[eval] hard gates: out-of-force {out_of_force} of {checked} items, "
        f"cross-tenant {cross_tenant}, wrong version {wrong_version} "
        f"→ {'pass' if hard_pass else 'FAIL'}",
        flush=True,
    )
    print(
        f"[eval] regression: {'pass' if regression_pass else 'FAIL'}"
        + "".join(f"\n  - {n}" for n in notes)
        + "".join(
            f"\n  - drop {d.corpus}/{d.split}/{d.variant} {d.metric} "
            f"{d.baseline:.3f} → {d.current:.3f}"
            for d in drops
        ),
        flush=True,
    )
    return 0 if hard_pass and regression_pass else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--profile", choices=["mock", "local"], default="mock")
    parser.add_argument("--index", choices=["memory", "postgres"], default="memory")
    parser.add_argument("--config", type=Path, default=ROOT / "config" / "evals" / "retrieval.yaml")
    parser.add_argument("--out", type=Path, default=ROOT / "evals" / "reports")
    parser.add_argument("--update-baseline", action="store_true")
    return asyncio.run(run(parser.parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
