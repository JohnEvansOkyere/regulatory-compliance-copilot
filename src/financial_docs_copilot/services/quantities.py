"""Quantities stated in regulatory text: durations, percentages and cedi amounts (INV-06).

Used by the citation verifier (a claim's quantities must appear in its quotes) and by conflict
detection (two in-force instruments stating different values for the same thing). Parsing is
deterministic and deliberately narrow: what it doesn't recognise, it ignores.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_WORDS: dict[str, int] = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "fifteen": 15,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "forty-eight": 48,
    "fifty": 50,
    "sixty": 60,
    "seventy-two": 72,
    "ninety": 90,
    "hundred": 100,
}
_NUMBER = r"(?:\d+(?:[.,]\d+)*|" + "|".join(sorted(_WORDS, key=len, reverse=True)) + ")"
_QUANTITY = re.compile(
    rf"\b(?P<n>{_NUMBER})[\s-]*(?P<unit>years?|months?|weeks?|days?|hours?|minutes?|%|percent|per\s+cent)"
    rf"|(?:ghs|gh¢|¢)\s*(?P<amount_pre>\d[\d,.]*)"
    rf"|\b(?P<amount_post>\d[\d,.]*)\s*(?:cedis?|ghs)\b",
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
    kind: str  # "year", "month", "week", "day", "hour", "minute", "percent" or "cedi"
    value: float


def _number(raw: str) -> float | None:
    word = raw.lower()
    if word in _WORDS:
        return float(_WORDS[word])
    try:
        return float(raw.replace(",", ""))
    except ValueError:
        return None


def _kind(unit: str) -> str:
    unit = unit.lower()
    if unit in {"%", "percent"} or unit.startswith("per"):
        return "percent"
    return unit.rstrip("s")


def parsed_quantities(text: str) -> set[Quantity]:
    """Quantities with their numeric value, so "six years" and "6 years" compare equal."""
    out: set[Quantity] = set()
    for m in _QUANTITY.finditer(text):
        if m.group("n") is not None:
            value = _number(m.group("n"))
            if value is not None:
                out.add(Quantity(_kind(m.group("unit")), value))
            continue
        amount = _number(m.group("amount_pre") or m.group("amount_post") or "")
        if amount is not None:
            out.add(Quantity("cedi", amount))
    return out
