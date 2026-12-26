"""Condensing older turns (M4-AT8)."""

from __future__ import annotations

from financial_docs_copilot.agents.history import RECENT_TURNS, condense
from financial_docs_copilot.agents.state import Turn


def _turns(n: int) -> list[Turn]:
    return [
        Turn(turn_id=f"{i}{r}", role=r, text=f"{'Q' if r == 'user' else 'A'}{i}")
        for i in range(1, n + 1)
        for r in ("user", "assistant")
    ]


def test_short_history_is_passed_as_it_is() -> None:
    turns = _turns(RECENT_TURNS // 2)
    assert condense(turns) == [{"role": t.role, "text": t.text} for t in turns]


def test_older_turns_become_a_list_of_questions_without_answers() -> None:
    summary, *recent = condense(_turns(20))
    assert len(recent) == RECENT_TURNS
    assert isinstance(summary, dict)
    text = str(summary["text"])
    assert summary["role"] == "summary"
    assert "7 older ones left out" in text
    assert "Q17" in text and "Q7" not in text.split() and "A17" not in text
