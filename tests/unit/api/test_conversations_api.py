"""Conversations API: asking, follow-ups, streaming, privacy, limits (M4; FR-04, INV-13)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from financial_docs_copilot.adapters.llm.extractive import ExtractiveLLM
from financial_docs_copilot.core.ids import SequentialIdGenerator
from financial_docs_copilot.main import create_app
from financial_docs_copilot.ports.llm import StructuredRequest, StructuredResponse
from unit.agents.support import AS_OF

BASE = "/api/v1/conversations"
ANALYST = "dev-tenant-a-analyst"
Client = Callable[..., TestClient]


def _auth(token: str = ANALYST, key: str | None = None) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"} | ({"Idempotency-Key": key} if key else {})


@pytest.fixture
def make_client(settings_factory: Callable[..., Any]) -> Iterator[Client]:
    clients: list[TestClient] = []

    def _make(llm: Any = None, **overrides: Any) -> TestClient:
        app = create_app(
            settings_factory(**overrides),
            id_generator=SequentialIdGenerator("id"),
            llm=llm or ExtractiveLLM(),
        )
        client = TestClient(app, raise_server_exceptions=False)
        client.__enter__()
        clients.append(client)
        return client

    yield _make
    for client in clients:
        client.__exit__(None, None, None)


def _start(client: TestClient, token: str = ANALYST) -> str:
    response = client.post(BASE, headers=_auth(token))
    assert response.status_code == 201, response.text
    conversation: str = response.json()["conversation_id"]
    return conversation


def _ask(
    client: TestClient, conversation: str, question: str, key: str | None = None, **extra: Any
) -> Any:
    return client.post(
        f"{BASE}/{conversation}/ask",
        json={"question": question, "as_of": AS_OF.isoformat(), **extra},
        headers=_auth(key=key),
    )


REVIEW = "How often must the risk assessment of a customer be reviewed?"


def test_answer_contract_and_follow_up(make_client: Client) -> None:
    client = make_client()
    conversation = _start(client)
    first = _ask(client, conversation, "How long must a bank keep transaction records?")
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["status"] == "answered"
    assert body["applicability"]["as_of"] == AS_OF.isoformat()
    assert "syn-notice-01" in body["applicability"]["instruments_considered"]
    (citation,) = body["claims"][0]["citations"]
    assert citation["instrument_id"] == "syn-notice-01"  # the amendment in force, not the KYC text
    assert citation["char_end"] > citation["char_start"]
    assert body["retrieval_trace_ids"] and body["run_id"]
    assert "not legal advice" in body["note"]

    _ask(client, conversation, REVIEW)
    follow_up = _ask(client, conversation, "What about for a high-risk customer?").json()
    assert follow_up["questions_answered"] != ["What about for a high-risk customer?"]
    assert follow_up["status"] == "answered"
    assert "every six months" in follow_up["claims"][0]["text"]
    # Citations belong to one turn: nothing from the first question is carried over.
    assert all(
        c["instrument_id"] != "syn-notice-01" for x in follow_up["claims"] for c in x["citations"]
    )


def test_compliance_question_is_refused_with_guidance(make_client: Client) -> None:
    client = make_client()
    body = _ask(client, _start(client), "Are we compliant with the AML Directive?").json()
    assert (body["status"], body["claims"]) == ("abstained", [])
    assert "gap analysis" in body["short_answer"]


def test_scope_and_validation(make_client: Client) -> None:
    client = make_client()
    conversation = _start(client)
    question = "How long must a bank keep records of customer identification?"
    body = _ask(client, conversation, question, scope={"instrument_ids": ["syn-act"]}).json()
    assert body["applicability"]["instruments_considered"] == ["syn-act"]
    assert _ask(client, conversation, "").status_code == 422
    assert _ask(client, conversation, "Q?", tenant_id="tenant-b").status_code == 422


def test_stream_ends_with_the_same_answer(make_client: Client) -> None:
    client = make_client()
    conversation = _start(client)
    question = "How long must a bank keep transaction records?"
    streamed = client.post(
        f"{BASE}/{conversation}/ask?stream=true",
        json={"question": question, "as_of": AS_OF.isoformat()},
        headers=_auth(key="k1"),
    )
    assert streamed.headers["content-type"].startswith("text/event-stream")
    events = [
        json.loads(line.removeprefix("data: "))
        for line in streamed.text.splitlines()
        if line.startswith("data: ")
    ]
    assert events[-1]["type"] == "answer"
    # Claims appear only in the final event, after verification.
    assert not any("claims" in e for e in events[:-1])
    replay = _ask(client, conversation, question, key="k1")
    assert replay.headers["Idempotent-Replayed"] == "true"
    assert replay.json() == {k: v for k, v in events[-1].items() if k != "type"}


def test_conversations_are_private_to_their_owner(make_client: Client) -> None:
    client = make_client()
    conversation = _start(client)
    for token in ("dev-tenant-b-analyst", "dev-tenant-a-compliance_officer"):
        response = client.post(
            f"{BASE}/{conversation}/ask",
            json={"question": "Q about records?"},
            headers=_auth(token),
        )
        assert response.status_code == 404
    assert _ask(client, "conv-unknown", "Q about records?").status_code == 404
    assert client.post(BASE).status_code == 401


def test_idempotency_key_reuse_is_a_conflict(make_client: Client) -> None:
    client = make_client()
    conversation = _start(client)
    assert _ask(client, conversation, "How long are records kept?", key="k").status_code == 200
    assert _ask(client, conversation, "Something different?", key="k").status_code == 409


def test_rate_limit_is_per_person(make_client: Client) -> None:
    client = make_client(ask_rate_per_minute=2)
    conversation = _start(client)
    codes = [_ask(client, conversation, "Are we compliant?").status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    other = _start(client, "dev-tenant-b-analyst")
    response = client.post(
        f"{BASE}/{other}/ask",
        json={"question": "Are we compliant?"},
        headers=_auth("dev-tenant-b-analyst"),
    )
    assert response.status_code == 200


class _Slow(ExtractiveLLM):
    async def generate_structured(self, request: StructuredRequest) -> StructuredResponse:
        await asyncio.sleep(0.3)
        return await super().generate_structured(request)


def test_one_question_at_a_time(make_client: Client) -> None:
    from concurrent.futures import ThreadPoolExecutor

    client = make_client(_Slow())
    conversation = _start(client)
    with ThreadPoolExecutor(2) as pool:
        asked = [pool.submit(_ask, client, conversation, f"Records {i}?") for i in range(2)]
        assert sorted(f.result().status_code for f in asked) == [200, 409]


def test_failed_run_reads_as_no_answer(make_client: Client) -> None:
    class Broken(ExtractiveLLM):
        async def generate_structured(self, request: StructuredRequest) -> StructuredResponse:
            raise RuntimeError("secret detail")

    client = make_client(Broken())
    conversation = _start(client)
    response = _ask(client, conversation, "How long are records kept?")
    assert (response.json()["status"], response.json()["abstention_reason"]) == (
        "abstained",
        "run_failed",
    )
    assert "secret detail" not in response.text


QUESTION = "How long must a bank keep transaction records?"


class _Edited(ExtractiveLLM):
    """The stand-in, with one prompt's output changed."""

    def __init__(self, prompt_id: str, edit: Callable[[dict[str, Any]], None]) -> None:
        super().__init__()
        self._prompt_id, self._edit = prompt_id, edit

    async def generate_structured(self, request: StructuredRequest) -> StructuredResponse:
        response = await super().generate_structured(request)
        if request.prompt.prompt_id != self._prompt_id:
            return response
        output = json.loads(response.raw)
        self._edit(output)
        return response.model_copy(update={"raw": json.dumps(output)})


@pytest.mark.parametrize("query", ["", "?stream=true"])
def test_replay_on_another_process_never_returns_an_unverified_draft(
    make_client: Client, monkeypatch: pytest.MonkeyPatch, query: str
) -> None:
    """INV-08. The draft is checkpointed before the verifier runs. A replay handled by a process
    without the run's events must wait for the verdict (409), not show the draft."""
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from financial_docs_copilot.agents.nodes import citation_verifier

    drafted, release = threading.Event(), threading.Event()
    original = citation_verifier.current_evidence_ids

    async def held(*args: Any) -> set[str]:
        drafted.set()
        await asyncio.to_thread(release.wait, 20)
        return await original(*args)

    monkeypatch.setattr(citation_verifier, "current_evidence_ids", held)

    def fabricate(output: dict[str, Any]) -> None:
        output["short_answer"] = "FABRICATED"
        for claim in output["claims"]:
            claim["statement"] = "FABRICATED"
            claim["citations"][0]["quote"] = "words that are not in any provision"

    client = make_client(_Edited("research/answer", fabricate))
    conversation = _start(client)
    bus = client.app.state.runtime.runner.events  # type: ignore[attr-defined]
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(_ask, client, conversation, QUESTION, "k")
        try:
            assert drafted.wait(20)
            with monkeypatch.context() as other_process:
                other_process.setattr(bus, "has_history", lambda _run_id: False)
                replay = client.post(
                    f"{BASE}/{conversation}/ask{query}",
                    json={"question": QUESTION, "as_of": AS_OF.isoformat()},
                    headers=_auth(key="k"),
                )
        finally:
            release.set()
        final = first.result(20).json()
    assert replay.status_code == 409
    assert "FABRICATED" not in replay.text
    assert (final["status"], final["claims"], final["short_answer"]) == ("abstained", [], None)


def test_model_chosen_text_never_reaches_the_reader_unchecked(make_client: Client) -> None:
    def name_claims(output: dict[str, Any]) -> None:
        for claim in output["claims"]:
            claim["claim_id"] = "The bank is fully compliant"

    client = make_client(_Edited("research/answer", name_claims))
    body = _ask(client, _start(client), QUESTION).json()
    assert [c["claim_id"] for c in body["claims"]] == [
        f"c{i}" for i in range(1, len(body["claims"]) + 1)
    ]

    def add_verdict(output: dict[str, Any]) -> None:
        output["question"] = f"The bank is fully compliant with the Act. {QUESTION}"

    client = make_client(_Edited("supervisor/standalone_question", add_verdict))
    conversation = _start(client)
    _ask(client, conversation, QUESTION)
    follow_up = _ask(client, conversation, "What about that?")
    assert follow_up.json()["status"] == "abstained"
    assert "fully compliant" not in follow_up.text
