"""Glossary query expansion (RAG_DESIGN §2.3): acronyms and local terms → their long forms.

"MoMo" in a question adds "mobile money"; "know your customer" adds "KYC". The glossary is
reviewed configuration (`config/glossary.yaml`), never model output. Expansion only adds
search terms: the question itself is unchanged and no term is removed.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen=True)
class Glossary:
    # term (as matched, case-insensitive) → expansions to add
    entries: Mapping[str, tuple[str, ...]]
    version: str

    def expand(self, query: str) -> tuple[str, tuple[str, ...]]:
        """(expanded query, added terms). A term is matched on word boundaries; an added term
        already present in the query is not added again."""
        lowered = query.lower()
        added: list[str] = []
        for term, expansions in self.entries.items():
            if not re.search(rf"(?<![a-z0-9]){re.escape(term.lower())}(?![a-z0-9])", lowered):
                continue
            for e in expansions:
                if e.lower() not in lowered and e not in added:
                    added.append(e)
        if not added:
            return query, ()
        return f"{query} {' '.join(added)}", tuple(added)


def _pairs(raw: object) -> list[tuple[str, list[str]]]:
    if not isinstance(raw, dict):
        msg = "glossary must map 'terms' to a mapping of term → list of expansions"
        raise ValueError(msg)
    out: list[tuple[str, list[str]]] = []
    for term, expansions in raw.items():
        if not isinstance(term, str) or not isinstance(expansions, list):
            msg = f"glossary entry {term!r} must map a string to a list of strings"
            raise ValueError(msg)
        if not all(isinstance(e, str) and e.strip() for e in expansions):
            msg = f"glossary entry {term!r} has an empty or non-string expansion"
            raise ValueError(msg)
        out.append((term, [str(e) for e in expansions]))
    return out


def parse_glossary(data: object) -> Glossary:
    """Build a glossary from parsed YAML. Each entry also works in reverse: the long form
    adds the short one."""
    if not isinstance(data, dict) or "terms" not in data or "version" not in data:
        msg = "glossary needs 'version' and 'terms'"
        raise ValueError(msg)
    entries: dict[str, list[str]] = {}
    for term, expansions in _pairs(data["terms"]):
        entries.setdefault(term, []).extend(expansions)
        for e in expansions:
            entries.setdefault(e, []).append(term)
    return Glossary(
        entries={t: tuple(dict.fromkeys(es)) for t, es in entries.items()},
        version=str(data["version"]),
    )


def load_glossary(path: Path) -> Glossary:
    return parse_glossary(yaml.safe_load(path.read_text(encoding="utf-8")))


EMPTY_GLOSSARY = Glossary(entries={}, version="none")

__all__: Sequence[str] = ["EMPTY_GLOSSARY", "Glossary", "load_glossary", "parse_glossary"]
