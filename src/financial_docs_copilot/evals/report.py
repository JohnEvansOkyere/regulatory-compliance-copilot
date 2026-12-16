"""Report writer: one JSON document (machine-readable, also the baseline format) and a Markdown
rendering of it. Only measured values appear; targets are labelled as targets (INV-17)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from financial_docs_copilot.evals.retrieval_suite import METRICS, Summary

TARGET_NOTE = "Initial target in docs/EVALUATION_PLAN.md: recall@5 ≥ 0.85. A target, not a result."


def summary_json(s: Summary) -> dict[str, Any]:
    return {
        "n": s.n,
        "searches": s.searches,
        "means": {k: _r(v) for k, v in s.means.items()},
        "ci95": {k: [_r(v[0]), _r(v[1])] if v else None for k, v in s.cis.items()},
        "latency_ms": {"p50": _r(s.latency_p50_ms, 1), "p95": _r(s.latency_p95_ms, 1)},
    }


def _r(v: float | None, digits: int = 4) -> float | None:
    return None if v is None else round(v, digits)


def _f(v: float | None, digits: int = 3) -> str:
    return "n/a" if v is None else f"{v:.{digits}f}"


def _ci(v: Sequence[float] | None) -> str:
    return "" if not v else f" [{v[0]:.2f}, {v[1]:.2f}]"


def render_markdown(report: dict[str, Any]) -> str:
    out: list[str] = []
    add = out.append
    gates = report["gates"]
    add(f"# Retrieval evaluation: {report['dataset']['name']} ({report['profile']} profile)\n")
    add(
        f"- Generated: {report['generated_on']} by `make eval` "
        f"(`python -m financial_docs_copilot.evals`), commit `{report['git_commit']}`"
    )
    add(f"- Profile: **{report['profile']}**; index: **{report['index']}**")
    models = report["models"]
    add(f"- Embeddings: `{models['embedding']}`; reranker: `{models['reranker']}`")
    add(f"- Glossary: `{models['glossary']}`; top_k {report['config']['top_k']}")
    add(f"- Config: `{report['config']['path']}` (sha256 `{report['config']['sha256'][:16]}…`)")
    for name, sha in report["dataset"]["files"].items():
        add(f"- Dataset `{name}`: sha256 `{sha[:16]}…`")
    for name, c in report["corpora"].items():
        add(
            f"- Corpus `{name}`: manifest sha256 `{c['manifest_sha256'][:16]}…`, "
            f"{c['versions']} versions, {c['provisions']} provisions; "
            f"parsers: {', '.join(c['pipelines']) or 'n/a'}"
        )
        if c["assumption"]:
            add(f"  - **Evaluation assumption:** {c['assumption']}")
    for name, reason in report["skipped_corpora"].items():
        add(f"- Corpus `{name}`: **skipped**: {reason}")
    b = report["config"]["bootstrap"]
    add(
        f"- Intervals: {int(b['confidence'] * 100)}% percentile bootstrap, "
        f"{b['resamples']} resamples, seed {b['seed']}"
    )
    add("")
    add(
        "Read this first: gold labels were written by the same author as the system (from the "
        "source text, before any tuning), and the dataset is small, hence wide intervals. "
        "Scores rank results; none is a confidence (INV-09). Questions without gold provisions "
        "(no-answer and out-of-force questions) aren't scored here; whether the system abstains "
        "is measured at answer level from M4. They still count in the hard gates. "
        "Real-corpus gold paths come from the parsed provision tree (hand-checked against the "
        "text, but the tree itself has no hand-labelled accuracy measure yet). An interval "
        "like [1.00, 1.00] is the bootstrap's limit at the ceiling, not certainty. " + TARGET_NOTE
    )
    if report["profile"] == "mock":
        add(
            "\n**Mock profile:** hash embeddings and a word-overlap reranker have no notion of "
            "meaning. These numbers check the pipeline and guard against regressions in CI; "
            "they say nothing about semantic retrieval quality."
        )
    add("\n## Gates\n")
    add("| Gate | Result | Value |")
    add("|---|---|---|")
    add(
        f"| Out-of-force items returned (M3-AT2, hard) | "
        f"{'pass' if gates['out_of_force'] == 0 else '**FAIL**'} | "
        f"{gates['out_of_force']} of {gates['items_checked']} items checked |"
    )
    add(
        f"| Cross-tenant items returned (hard) | "
        f"{'pass' if gates['cross_tenant'] == 0 else '**FAIL**'} | "
        f"{gates['cross_tenant']} (no tenant units are indexed before M6) |"
    )
    add(
        f"| Wrong version on date questions (hard, hand-labelled) | "
        f"{'pass' if gates.get('wrong_version', 0) == 0 else '**FAIL**'} | "
        f"{gates.get('wrong_version', 0)} hits from another version of a gold instrument |"
    )
    reg = gates["regression"]
    reg_value = (
        f"vs `{reg['compared_to']}`, max drop {reg['max_drop']}"
        if reg["compared_to"]
        else "no baseline"
    )
    add(
        f"| Regression vs baseline (M3-AT7) | "
        f"{'pass' if reg['pass'] else '**FAIL**'} | {reg_value} |"
    )
    for d in reg["drops"]:
        add(
            f"\n- Drop: {d['corpus']}/{d['split']}/`{d['variant']}` {d['metric']} "
            f"{d['baseline']:.3f} → {d['current']:.3f}"
        )
    for note in reg["notes"]:
        add(f"- Note: {note}")

    primary = report["config"]["primary_key"]
    add(f"\n## Primary configuration: `{primary}`\n")
    add("| Corpus | Split | n | " + " | ".join(METRICS) + " | p50 ms | p95 ms |")
    add("|---|---|---|" + "---|" * len(METRICS) + "---|---|")
    for corpus, splits in report["results"].items():
        for split, variants in splits.items():
            s = variants.get(primary)
            if s is None:
                continue
            cells = [f"{_f(s['means'][k])}{_ci(s['ci95'][k])}" for k in METRICS]
            add(
                f"| {corpus} | {split} | {s['n']} | "
                + " | ".join(cells)
                + f" | {_f(s['latency_ms']['p50'], 1)} | {_f(s['latency_ms']['p95'], 1)} |"
            )
    add("\nrecall@5 by category (primary configuration):\n")
    add("| Corpus | Split | Category | n | recall@5 |")
    add("|---|---|---|---|---|")
    for corpus, splits in report["categories"].items():
        for split, cats in splits.items():
            for cat, (n, value) in sorted(cats.items()):
                add(f"| {corpus} | {split} | {cat} | {n} | {_f(value)} |")

    add("\n## Ablation (unit strategy x retriever x rerank x expansion)\n")
    add(
        "Dev split only: configurations are compared on dev, and test is scored for the "
        "primary configuration only, so it stays unseen for the alternatives (EVALUATION_PLAN: "
        "never tune on test)."
    )
    add(
        "\n**Caveat on `fixed` windows:** a window spans several provisions and gets credit for "
        "each one it touches, so it finds gold more easily while returning less precise "
        "evidence (its provenance names one provision; its text spans neighbours). Compare it "
        "with that in mind; the app's default configuration doesn't use it."
    )
    for corpus, splits in report["results"].items():
        for split, variants in splits.items():
            add(f"\n### {corpus} / {split}\n")
            add(
                "| Configuration | n | recall@1 | recall@5 | recall@10 | MRR | nDCG@10 "
                "| p50 ms | p95 ms |"
            )
            add("|---|---|---|---|---|---|---|---|---|")
            for key, s in sorted(variants.items()):
                mark = " ★" if key == primary else ""
                mm = s["means"]
                add(
                    f"| `{key}`{mark} | {s['n']} | {_f(mm['recall@1'])} | {_f(mm['recall@5'])} | "
                    f"{_f(mm['recall@10'])} | {_f(mm['mrr'])} | {_f(mm['ndcg@10'])} | "
                    f"{_f(s['latency_ms']['p50'], 1)} | {_f(s['latency_ms']['p95'], 1)} |"
                )
    if report["skipped_variants"]:
        add("\nConfigurations not run:\n")
        for key, reason in sorted(report["skipped_variants"].items()):
            add(f"- `{key}`: {reason}")

    add(f"\n## Failure cases (primary configuration, dev first): {len(report['failure_cases'])}\n")
    if not report["failure_cases"]:
        add("None: every scored question had all its gold provisions in the top 5.")
    for fc in report["failure_cases"]:
        add(
            f"- **{fc['id']}** ({fc['corpus']}, {fc['split']}, {fc['category']}, as of "
            f"{fc['as_of']}): “{fc['question']}”"
        )
        add(f"  - gold: {', '.join(f'`{g}`' for g in fc['gold'])}")
        add(f"  - recall@5 {_f(fc['recall@5'])}, MRR {_f(fc['mrr'])}; top 3 returned:")
        for t in fc["top"]:
            heading = f" ({t['heading']})" if t["heading"] else ""
            add(f"    {t['rank']}. `{t['provision']}`{heading}")
    add("")
    return "\n".join(out)
