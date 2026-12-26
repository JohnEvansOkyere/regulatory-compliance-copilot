"""A rule-based stand-in for a language model (INV-16): deterministic, offline, free.

`LLM_PROVIDER=extractive`. It really searches, opens provisions, grades them by how many of the
question's words they contain, follows definitions and cross-references, and "answers" by quoting
the best-matching text word for word. So the whole research loop runs on any question, in CI, in
the notebooks and in the evals, without a script that knows the answers.

It is **not** a language model. It can't paraphrase, reason or notice that a passage about the
right subject answers a different question. Numbers measured with it describe the pipeline and
the checks around the model, not the quality a real model would reach (INV-17).

Tasks other than the supervisor's and research's go to `fallback`.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from pydantic import JsonValue

from financial_docs_copilot.ports.llm import (
    LLMProvider,
    LLMUsage,
    StructuredRequest,
    StructuredResponse,
    ToolCallOutcome,
    ToolCallRequest,
    ToolExecutor,
    ToolLoopRequest,
    ToolLoopResponse,
    TurnHook,
)

MODEL_ID = "extractive-rules-v1"

# Share of the question's content words found in the best opened provision.
SUFFICIENT = 0.6
PARTIAL = 0.45
OPEN_PER_QUESTION = 2
WHOLE_PROVISION_WORDS = 70
SECOND_CLAIM_RATIO = 0.8

# A paragraph number such as 4.2.2 is one word.
_WORD = re.compile(r"[a-z0-9]+(?:\.[0-9]+)*")
_STOP = frozenset(
    """
    a an and any are as at be been by can do does did for from has have how i if in into is it
    its let may me must my not of on or our should so that the their them then there they this
    to under us was we were what when where which who whom whose why will with would you your
    about before after long much many often say says said does need needs get gets one
    """.split()  # noqa: SIM905
)
_SUFFIXES = ("ations", "ation", "ements", "ement", "ingly", "ings", "ing", "ed", "es", "s")

_OFF_TOPIC = re.compile(
    r"\b(?:weather|football|recipe|joke|poem|song|movie|horoscope|"
    r"should\s+(?:we|i)\s+(?:sue|invest)|legal\s+strategy|win\s+(?:the|a|our)\s+(?:case|lawsuit))\b",
    re.IGNORECASE,
)
_SPLIT = re.compile(
    r"\?\s+(?:and\s+)?|,?\s+and\s+(?=(?:what|which|who|when|where|how|why)\b)", re.IGNORECASE
)
_FOLLOW_UP = re.compile(
    r"^(?:and\s+)?(?:what|how)\s+about\s+(?P<topic>.+?)\??$|^and\s+(?P<rest>.+?)\??$", re.IGNORECASE
)
_STARTS_WITH_PREPOSITION = re.compile(r"(?:under|in|at|by|with|on|before|after)\b", re.IGNORECASE)
_FOR = re.compile(r"\b(?:a|an|the|every|each|new)?\s*\b(?:bank|banks|institution|institutions)\b")
_DEFINITION = re.compile(
    r"(?:meaning\s+of|definition\s+of|define[sd]?|what\s+does|counts?\s+as|meant\s+by)\s+"
    r"(?:an?\s+|the\s+term\s+)?['\"\u2018\u201c]?(?P<term>[a-z][a-z -]{2,50}?)['\"\u2019\u201d]?"
    r"(?=\s+mean|\s+under|\s+in\s|\s+for\s|[?,.]|$)",
    re.IGNORECASE,
)
_NEW_SENTENCE = re.compile(r"(?<=[a-z]\.)\s+(?=[A-Z<])")
_REFERENCE = re.compile(r"\b(?:section|paragraph|regulation)\s+\d", re.IGNORECASE)


def _stem(word: str) -> str:
    if word.endswith(("ies", "ied")) and len(word) > 4:
        return word[:-3] + "y"
    for suffix in _SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            return word[: -len(suffix)]
    return word


def _terms(text: str) -> frozenset[str]:
    return frozenset(_stem(w) for w in _WORD.findall(text.lower()) if w not in _STOP)


def _coverage(question: str, text: str) -> float:
    wanted = _terms(question)
    return len(wanted & _terms(text)) / len(wanted) if wanted else 0.0


def _searchable(item: Mapping[str, JsonValue]) -> str:
    """An item's words, including which instrument and paragraph it is ("aml", "4.2.2")."""
    instrument = str(item.get("instrument") or item.get("instrument_id") or "").replace("-", " ")
    return f"{instrument} {item.get('path') or ''} {item.get('text') or ''}"


def _tokens(value: object) -> int:
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True, default=str)
    return len(text) // 4 + 1


def _usage(inputs: object, output: object) -> LLMUsage:
    """Token counts are estimates (four characters each), so budgets behave realistically."""
    return LLMUsage(model=MODEL_ID, tokens_in=_tokens(inputs), tokens_out=_tokens(output))


def _strings(value: JsonValue) -> list[str]:
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def _records(value: JsonValue) -> list[dict[str, JsonValue]]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


@dataclass(frozen=True)
class _Opened:
    provision_id: str
    text: str  # with its instrument and path, for word matching


@dataclass
class _Loop:
    """One tool loop: takes turns, keeps the conversation size for token estimates."""

    request: ToolLoopRequest
    execute: ToolExecutor
    on_turn: TurnHook
    opened: dict[str, _Opened] = field(default_factory=dict)
    usage: list[LLMUsage] = field(default_factory=list)
    iterations: int = 0
    seen_chars: int = 0
    stopped: ToolLoopResponse | None = None

    def _response(self, raw: str | None, reason: str) -> ToolLoopResponse:
        return ToolLoopResponse.model_validate(
            {
                "raw_final": raw,
                "iterations": self.iterations,
                "stop_reason": reason,
                "usage": self.usage,
            }
        )

    async def _charge(self, output: object, final: str | None) -> bool:
        base = _usage(self.request.inputs, output)
        used = base.model_copy(update={"tokens_in": base.tokens_in + self.seen_chars // 4})
        self.usage.append(used)
        return await self.on_turn(used, final)

    async def turn(self, calls: Sequence[ToolCallRequest]) -> list[ToolCallOutcome]:
        """One model turn asking for `calls`. Nothing runs once the loop has stopped."""
        if self.stopped is not None or not calls:
            return []
        if self.iterations >= self.request.max_iterations:
            return []  # out of turns: grade what is open
        self.iterations += 1
        if not await self._charge([c.model_dump() for c in calls], None):
            self.stopped = self._response(None, "halted")
            return []
        outcomes: list[ToolCallOutcome] = []
        for call in calls:
            outcome = await self.execute(call)
            if outcome.halt:
                self.stopped = self._response(None, "halted")
                return []
            outcomes.append(outcome)
            self.seen_chars += len(json.dumps(outcome.result, default=str))
        return outcomes

    async def finish(self, output: Mapping[str, JsonValue]) -> ToolLoopResponse:
        if self.stopped is not None:
            return self.stopped
        raw = json.dumps(output, sort_keys=True)
        await self._charge(raw, raw)
        return self._response(raw, "final")

    def keep(self, outcomes: Iterable[ToolCallOutcome]) -> None:
        for outcome in outcomes:
            if not isinstance(outcome.result, dict):
                continue
            found = [outcome.result.get("provision")]
            found += [d.get("provision") for d in _records(outcome.result.get("definitions"))]
            for p in found:
                if isinstance(p, dict):
                    key = str(p["provision_id"])
                    self.opened[key] = _Opened(key, _searchable(p))


def _call(tool: str, **args: JsonValue) -> ToolCallRequest:
    return ToolCallRequest(tool=tool, args=args)


class ExtractiveLLM:
    def __init__(self, fallback: LLMProvider | None = None) -> None:
        self._fallback = fallback

    # ------------------------------------------------------------ structured calls

    async def generate_structured(self, request: StructuredRequest) -> StructuredResponse:
        inputs = request.inputs
        question = str(inputs.get("question") or "")
        output: dict[str, JsonValue]
        match request.prompt.prompt_id:
            case "supervisor/classify_intent":
                output = self._intent(question)
            case "supervisor/decompose_question":
                parts: list[JsonValue] = [f"{p}?" for p in self._parts(question)[:4]]
                output = {"sub_questions": parts or [question]}
            case "supervisor/standalone_question":
                output = {"question": self._standalone(question, _records(inputs.get("history")))}
            case "research/grade_evidence":
                texts = [_searchable(e) for e in _records(inputs.get("already_opened"))]
                output = self._grade(_strings(inputs.get("questions")), texts)
            case "research/answer":
                output = self._answer(
                    _strings(inputs.get("questions")), _records(inputs.get("evidence"))
                )
            case other:
                if self._fallback is None:
                    msg = f"the extractive provider has no rules for {other!r}"
                    raise NotImplementedError(msg)
                return await self._fallback.generate_structured(request)
        raw = json.dumps(output, sort_keys=True)
        return StructuredResponse(raw=raw, usage=_usage(inputs, raw))

    @staticmethod
    def _parts(question: str) -> list[str]:
        # Only what is asked: a sentence that isn't a question is left out if there is one that is.
        sentences = re.split(r"(?<=[.!?])\s+", question)
        asked = " ".join(s for s in sentences if s.endswith("?")) or question
        return [part for raw in _SPLIT.split(asked) if len((part := raw.strip(" ?,")).split()) >= 3]

    def _intent(self, question: str) -> dict[str, JsonValue]:
        if _OFF_TOPIC.search(question):
            return {"intent": "out_of_scope", "multi_part": False}
        if not _terms(question):
            return {"intent": "unclear", "multi_part": False}
        parts = self._parts(question)
        split = len(parts) > 1 or (bool(parts) and len(parts[0]) < len(question.strip()) - 3)
        return {"intent": "regulatory_question", "multi_part": split}

    @staticmethod
    def _standalone(question: str, history: Sequence[Mapping[str, JsonValue]]) -> str:
        """ "What about X?" repeats the last question with X in place of the bank, or added."""
        match = _FOLLOW_UP.match(question.strip())
        asked = [str(t.get("text", "")) for t in history if t.get("role") == "user"]
        if match is None or not asked:
            return question
        previous = asked[-1].strip().rstrip("?")
        topic = (match["topic"] or match["rest"]).strip()
        topic = re.sub(r"^for\s+", "", topic, flags=re.IGNORECASE)
        swapped, count = _FOR.subn(f" {topic}", previous, count=1)
        return (
            f"{' '.join(swapped.split())}?"
            if count
            else (
                f"{previous} {topic}?"
                if _STARTS_WITH_PREPOSITION.match(topic)
                else f"{previous} for {topic}?"
            )
        )

    @staticmethod
    def _grade(questions: Sequence[str], texts: Sequence[str]) -> dict[str, JsonValue]:
        """The least-covered question decides."""
        best = [max((_coverage(q, t) for t in texts), default=0.0) for q in questions]
        if best and min(best) >= SUFFICIENT:
            return {"grade": "sufficient", "missing": None}
        lacking = [q for q, b in zip(questions, best, strict=True) if b < SUFFICIENT]
        grade = "partial" if best and max(best) >= PARTIAL else "irrelevant"
        return {"grade": grade, "missing": " ".join(lacking)[:1000]}

    # ------------------------------------------------------------ drafting

    @staticmethod
    def _passage(question: str, text: str) -> str:
        """The whole provision if it is one short sentence, else its best-matching sentence."""
        flat = " ".join(text.split())
        if len(flat.split()) <= WHOLE_PROVISION_WORDS and not _NEW_SENTENCE.search(flat):
            return flat
        sentences = re.split(r"(?<=[a-z)][.;:])\s+(?=[(A-Z0-9\"\u201c<])", flat)
        usable = [s for s in sentences if len(s.split()) >= 5] or [flat]
        return max(usable, key=lambda s: _coverage(question, s))

    def _answer(
        self, questions: Sequence[str], evidence: Sequence[Mapping[str, JsonValue]]
    ) -> dict[str, JsonValue]:
        claims: list[JsonValue] = []
        used: set[str] = set()
        for question in questions:
            scored = sorted(
                (
                    (_coverage(question, _searchable(e)), -position, e)
                    for position, e in enumerate(evidence)
                ),
                key=lambda s: (s[0], s[1]),
                reverse=True,
            )
            if not scored or scored[0][0] < PARTIAL:
                continue
            for score, _, item in scored[:OPEN_PER_QUESTION]:
                quote = self._passage(question, str(item["text"]))
                if score < scored[0][0] * SECOND_CLAIM_RATIO or quote in used:
                    continue
                used.add(quote)
                claims.append(
                    {
                        "claim_id": f"c{len(claims) + 1}",
                        "statement": quote,
                        "kind": "regulatory_text",
                        "citations": [{"evidence_id": item["evidence_id"], "quote": quote}],
                    }
                )
        return {"claims": claims, "short_answer": None, "conflicts": [], "abstained": not claims}

    # ------------------------------------------------------------ the research loop

    async def tool_loop(
        self, request: ToolLoopRequest, execute: ToolExecutor, on_turn: TurnHook
    ) -> ToolLoopResponse:
        if request.prompt.prompt_id != "research/grade_evidence":
            if self._fallback is None:
                msg = f"the extractive provider has no rules for {request.prompt.prompt_id!r}"
                raise NotImplementedError(msg)
            return await self._fallback.tool_loop(request, execute, on_turn)

        questions = _strings(request.inputs.get("questions"))
        loop = _Loop(request, execute, on_turn)
        for e in _records(request.inputs.get("already_opened")):
            key = str(e["evidence_id"]).removeprefix("ev-")
            loop.opened[key] = _Opened(key, _searchable(e))
        again = bool(request.inputs.get("missing"))

        searches = [
            _call(
                "search_provisions",
                # Second round: only the words that carry meaning, and look further down.
                query=" ".join(w for w in _WORD.findall(q.lower()) if w not in _STOP) or q
                if again
                else q,
                top_k=10 if again else 5,
            )
            for q in questions
        ]
        terms = dict.fromkeys(m["term"].strip() for q in questions for m in _DEFINITION.finditer(q))
        lookups = [_call("get_definition", term=t) for t in terms]
        references = [
            _call("follow_cross_reference", provision_id=o.provision_id)
            for o in list(loop.opened.values())[:3]
            if again and _REFERENCE.search(o.text)
        ]
        outcomes = await loop.turn([*searches, *lookups, *references])
        loop.keep(outcomes)

        wanted: dict[str, None] = {}
        for question, outcome in zip(questions, outcomes, strict=False):
            hits = _records(outcome.result.get("hits")) if isinstance(outcome.result, dict) else []
            ranked = sorted(
                hits,
                key=lambda h: (
                    -_coverage(
                        question, f"{_searchable(h)} {h.get('heading') or ''} {h['snippet']}"
                    ),
                    int(str(h["rank"])),
                ),
            )
            # The search engine's first hit is always opened, whatever its wording.
            first = [h for h in hits if str(h["rank"]) == "1"]
            wanted |= dict.fromkeys(
                str(h["provision_id"]) for h in [*first, *ranked[:OPEN_PER_QUESTION]]
            )
        for outcome in outcomes[len(questions) + len(lookups) :]:
            targets = (
                _records(outcome.result.get("targets")) if isinstance(outcome.result, dict) else []
            )
            wanted |= {str(t["to_provision_id"]): None for t in targets if t.get("resolved")}
        fresh = [p for p in wanted if p not in loop.opened]
        loop.keep(await loop.turn([_call("get_provision", provision_id=p) for p in fresh]))
        return await loop.finish(self._grade(questions, [o.text for o in loop.opened.values()]))
