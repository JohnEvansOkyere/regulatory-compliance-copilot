"""Conversation history for follow-up questions (M4-AT8).

The last few turns are given word for word. Older turns are condensed by code, not by a model:
the questions that were asked, shortened, and nothing about the answers. That is enough to work
out what "it" refers to, costs no tokens, and can't introduce a statement nobody verified.
"""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import JsonValue

from financial_docs_copilot.agents.state import Turn

RECENT_TURNS = 6  # three questions with their answers
MAX_CONDENSED_QUESTIONS = 10
MAX_QUESTION_CHARS = 200
MAX_TURN_CHARS = 1200


def _short(text: str, limit: int) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def condense(turns: Sequence[Turn], recent: int = RECENT_TURNS) -> list[JsonValue]:
    """The history as prompt input: one summary entry (if there are older turns), then the
    recent turns."""
    older, latest = list(turns[:-recent]), turns[-recent:]
    out: list[JsonValue] = []
    questions = [_short(t.text, MAX_QUESTION_CHARS) for t in older if t.role == "user"]
    if questions:
        dropped = len(questions) - MAX_CONDENSED_QUESTIONS
        listed = "\n".join(f"- {q}" for q in questions[-MAX_CONDENSED_QUESTIONS:])
        lead = "Earlier questions in this conversation"
        if dropped > 0:
            lead += f" ({dropped} older ones left out)"
        out.append({"role": "summary", "text": f"{lead}:\n{listed}"})
    out.extend({"role": t.role, "text": _short(t.text, MAX_TURN_CHARS)} for t in latest)
    return out
