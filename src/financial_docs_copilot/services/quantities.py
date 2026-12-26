"""Quantities stated in regulatory text: durations, percentages, cedis, penalty units (INV-06).

Used by the citation verifier (a claim's quantities must appear in its quotes) and by conflict
detection (two in-force instruments stating different values for the same thing). Parsing is
deterministic and deliberately narrow: what it doesn't recognise, it ignores.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_UNITS = (
    *("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"),
    *("ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen"),
    *("eighteen", "nineteen"),
)
_TENS = ("twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
_SCALES: dict[str, int] = {
    "hundred": 100,
    "thousand": 1_000,
    "million": 1_000_000,
    "billion": 1_000_000_000,
}
_WORDS: dict[str, int] = {w: i for i, w in enumerate(_UNITS)} | {
    w: 10 * i for i, w in enumerate(_TENS, start=2)
}
_WORD = "|".join(sorted([*_WORDS, *_SCALES], key=len, reverse=True))
_DIGITS = r"\d+(?:[.,]\d+)*"
# "6", "10,000", "forty-eight", "one hundred and twenty", "10 million", "fifty thousand".
_NUMBER = (
    rf"(?:{_DIGITS}(?:\s+(?:{'|'.join(_SCALES)}))*|(?:{_WORD})(?:[\s-]+(?:and\s+)?(?:{_WORD}))*)"
)
_QUANTITY = re.compile(
    rf"\b(?P<n>{_NUMBER})[\s-]*(?P<unit>(?:(?:working|business|clear)\s+)?"
    r"(?:years?|months?|weeks?|days?|hours?|minutes?)|%|percent|per\s+cent|cedis?|ghs|penalty\s+units?)"
    rf"|(?:ghs|gh¢|¢)\s*(?P<amount>{_DIGITS}(?:\s+(?:{'|'.join(_SCALES)}))*)",
    re.IGNORECASE,
)


def squash(text: str) -> str:
    """Lower-case, hyphens as spaces, whitespace collapsed: the form quantities are compared in."""
    return " ".join(text.lower().replace("-", " ").split())


def quantities(text: str) -> set[str]:
    """Durations, percentages and cedi amounts stated in `text`, normalised (as written)."""
    return {squash(m.group(0)) for m in _QUANTITY.finditer(text)}


@dataclass(frozen=True)
class Quantity:
    kind: str  # e.g. "year", "working day", "percent", "cedi", "penalty unit"
    value: float


def _number(raw: str) -> float | None:
    total = current = 0.0
    for part in re.split(r"[\s-]+", raw.lower()):
        if part == "and":
            continue
        if part in _SCALES:
            current = (current or 1) * _SCALES[part]
            if _SCALES[part] >= 1_000:
                total, current = total + current, 0.0
        elif part in _WORDS:
            current += _WORDS[part]
        else:
            try:
                current += float(part.replace(",", ""))
            except ValueError:
                return None
    return total + current


def _kind(unit: str) -> str:
    unit = " ".join(unit.lower().split())
    if unit in {"%", "percent"} or unit.startswith("per"):
        return "percent"
    return "cedi" if unit == "ghs" else unit.rstrip("s")


def parsed_quantities(text: str) -> set[Quantity]:
    """Quantities with their numeric value, so "six years" and "6 years" compare equal."""
    out: set[Quantity] = set()
    for m in _QUANTITY.finditer(text):
        raw, unit = (m["n"], m["unit"]) if m["n"] is not None else (m["amount"], "cedi")
        value = _number(raw)
        if value is not None:
            out.add(Quantity(_kind(unit), value))
    return out
