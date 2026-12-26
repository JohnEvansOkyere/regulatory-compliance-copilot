"""The Claude adapter against a fake client: no network, no key, no cost."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import pytest

from financial_docs_copilot.adapters.llm.claude import ClaudeLLM, cost_usd_micros, output_schema
from financial_docs_copilot.agents.outputs import AnswerOutput, EvidenceGrade, IntentOutput
from financial_docs_copilot.ports.llm import (
    LLMUsage,
    PromptRef,
    StructuredRequest,
    ToolCallOutcome,
    ToolCallRequest,
    ToolLoopRequest,
    ToolLoopResponse,
    ToolSpec,
)
from financial_docs_copilot.services.prompts import PromptLibrary

pytestmark = pytest.mark.anyio
PROMPTS = PromptLibrary.load(Path(__file__).resolve().parents[3] / "prompts")
MODEL = "claude-sonnet-5-6"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def _response(stop: str, *blocks: NS) -> NS:
    usage = NS(
        input_tokens=100,
        output_tokens=10,
        cache_creation_input_tokens=None,
        cache_read_input_tokens=5,
    )
    return NS(stop_reason=stop, content=list(blocks), usage=usage)


def _text(text: str) -> NS:
    return NS(type="text", text=text)


THINKING = NS(type="thinking", thinking="PRIVATE THOUGHTS", signature="s")


def _use(call_id: str, name: str, **args: Any) -> NS:
    return NS(type="tool_use", id=call_id, name=name, input=args)


class FakeClient:
    def __init__(self, *responses: NS) -> None:
        self._responses = list(responses)
        self.requests: list[dict[str, Any]] = []
        self.messages = self

    async def create(self, **kwargs: Any) -> NS:
        self.requests.append(copy.deepcopy(kwargs))
        return self._responses.pop(0)


def _structured(**extra: Any) -> StructuredRequest:
    return StructuredRequest(
        task="supervisor",
        prompt=PromptRef(prompt_id="supervisor/classify_intent", version=1),
        inputs={"question": "How long?"},
        output_schema=IntentOutput.model_json_schema(),
        **extra,
    )


async def test_structured_call_uses_the_prompt_file_and_reports_usage() -> None:
    client = FakeClient(_response("end_turn", THINKING, _text('{"intent": "unclear"}')))
    out = await ClaudeLLM(client, MODEL, PROMPTS).generate_structured(_structured())
    assert json.loads(out.raw) == {"intent": "unclear"}
    assert (out.usage.tokens_in, out.usage.tokens_out) == (105, 10)
    assert out.usage.cost_usd_micros == 105 * 2 + 10 * 10
    (sent,) = client.requests
    assert "How long?" in sent["messages"][0]["content"]
    assert "How long?" not in sent["system"]
    assert sent["output_config"]["format"]["type"] == "json_schema"
    assert "PRIVATE" not in out.model_dump_json()


@pytest.mark.parametrize("stop", ["max_tokens", "refusal", "schema_enforcement_failed"])
async def test_an_unfinished_response_is_invalid_not_parsed(stop: str) -> None:
    client = FakeClient(_response(stop, _text('{"intent": "regulatory_question"}')))
    out = await ClaudeLLM(client, MODEL, PROMPTS).generate_structured(_structured())
    assert out.raw == ""  # fails validation → one retry → human (INV-07)


async def test_retry_tells_the_model_what_was_wrong() -> None:
    client = FakeClient(_response("end_turn", _text("{}")))
    request = _structured(previous_error="intent: missing")
    await ClaudeLLM(client, MODEL, PROMPTS).generate_structured(request)
    assert "intent: missing" in client.requests[0]["messages"][0]["content"]


async def _loop(
    client: FakeClient, *, max_iterations: int = 6, halt: bool = False, within: bool = True
) -> tuple[ToolLoopResponse, list[ToolCallRequest], list[str | None]]:
    calls: list[ToolCallRequest] = []
    turns: list[str | None] = []

    async def execute(call: ToolCallRequest) -> ToolCallOutcome:
        calls.append(call)
        if call.tool == "forbidden":
            return ToolCallOutcome(ok=False, error_code="tool_refused")
        return ToolCallOutcome(ok=True, result={"hits": []}, halt=halt)

    async def on_turn(usage: LLMUsage, output: str | None) -> bool:
        turns.append(output)
        return within

    request = ToolLoopRequest(
        task="research",
        prompt=PromptRef(prompt_id="research/grade_evidence", version=1),
        inputs={"questions": ["q"], "already_opened": [], "missing": None},
        tools=[ToolSpec(name="search_provisions", description="d", args_schema={})],
        output_schema=EvidenceGrade.model_json_schema(),
        max_iterations=max_iterations,
    )
    return (
        await ClaudeLLM(client, MODEL, PROMPTS).tool_loop(request, execute, on_turn),
        calls,
        turns,
    )


FINAL = _response("end_turn", _text('{"grade": "sufficient", "missing": null}'))


async def test_tool_loop_runs_parallel_calls_and_only_appends_messages() -> None:
    first = _response(
        "tool_use", THINKING, _use("1", "search_provisions", query="a"), _use("2", "forbidden")
    )
    client = FakeClient(first, FINAL)
    out, calls, turns = await _loop(client)
    assert (out.stop_reason, out.iterations, len(out.usage)) == ("final", 1, 2)
    assert [c.tool for c in calls] == ["search_provisions", "forbidden"]
    assert turns == [None, out.raw_final]
    before, after = (r["messages"] for r in client.requests)
    assert after[: len(before)] == before
    assert after[1]["content"] == first.content  # thinking goes back unchanged
    results = after[2]["content"]
    assert [(r["tool_use_id"], r["is_error"]) for r in results] == [("1", False), ("2", True)]
    assert "PRIVATE" not in out.model_dump_json()


async def test_tool_loop_asks_for_the_grade_when_iterations_run_out() -> None:
    client = FakeClient(_response("tool_use", _use("1", "search_provisions")), FINAL)
    out, _, _ = await _loop(client, max_iterations=1)
    assert out.stop_reason == "final"
    assert [r["tool_choice"]["type"] for r in client.requests] == ["auto", "none"]


async def test_tool_loop_stops_when_the_budget_or_the_runtime_says_so() -> None:
    use = _response("tool_use", _use("1", "search_provisions"))
    out, calls, _ = await _loop(FakeClient(use), within=False)
    assert (out.stop_reason, calls) == ("halted", [])  # over budget: its tools never run
    out, calls, _ = await _loop(FakeClient(use), halt=True)
    assert (out.stop_reason, len(calls)) == ("halted", 1)


def test_schema_is_sent_without_unsupported_rules() -> None:
    schema = output_schema(AnswerOutput.model_json_schema())
    assert schema["additionalProperties"] is False
    assert schema["required"] == list(schema["properties"])
    assert '"maxLength":' not in json.dumps(schema)


def test_unknown_model_has_no_invented_price() -> None:
    assert cost_usd_micros("some-other-model", 1000, 1000) == 0
