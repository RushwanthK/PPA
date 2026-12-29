"""Traces for AI Insights: complete, harmless when off or broken, and never carrying secrets."""

import asyncio
import json

import httpx
import pytest

from app.assistant.data_agent import DataAgent
from app.assistant.trace import Trace, TraceSender, controls, prompt_parts
from app.assistant.usage import AuditRecord
from app.config import Settings
from app.llm.base import LLMError, LLMResult
from app.llm.router import FallbackChatModel
from tests.fake_flask import sample_flask
from tests.test_assistant_service import FakeChat, kb, service  # noqa: F401 (kb is a fixture)
from tests.test_data_agent import TOKEN, FakeModel, call, reply

KEY = "service-key-" + "x" * 40


def sender(received, status=202):
    def handle(request):
        received.append(request)
        return httpx.Response(status)
    return TraceSender("http://insights.test/", KEY, httpx.AsyncClient(transport=httpx.MockTransport(handle)))


async def ask(pool, embedder, chat, question="How do I pay my card bill?", **overrides):
    received = []
    svc = service(pool, embedder, chat, **overrides)
    svc.tracer = sender(received)
    result = await svc.ask(42, question)
    await asyncio.gather(*svc.tracer._tasks)
    assert received[0].headers["X-Service-Key"] == KEY
    return result, json.loads(received[0].content)


@pytest.mark.integration
async def test_help_trace_shows_search_gate_context_and_tokens(pool, kb):  # noqa: F811
    result, body = await ask(pool, kb, FakeChat())
    trace = body["trace"]
    assert body["user_id"] == 42 and trace["answer"] == result.answer
    assert trace["retrieval"]["vector"][0]["similarity"] <= 1
    assert trace["gate"]["passed"] and trace["context"]["limit"] == 1800
    assert [r["source_id"] for r in trace["retrieval"]["ranking"] if r["sent"]][0] == "S1"
    trip = trace["trips"][0]
    assert (trip["in"], trip["out"]) == (300, 40)
    assert [p["part"] for p in trip["parts"]] == ["rules", "sources", "question"]
    assert trip["estimated_in"] == sum(p["tokens"] for p in trip["parts"])
    assert trace["usage_after"]["requests_used"] == 1
    assert [s["name"] for s in trace["stages"]] == ["Daily quota", "Guardrails", "Search", "Relevance gate",
                                                     "Fit context", "Check answer"]


@pytest.mark.integration
async def test_each_dropped_chunk_names_its_limit(pool, kb):  # noqa: F811
    _, body = await ask(pool, kb, FakeChat(), RAG_TOP_K=1)
    assert [r["dropped_by"] for r in body["trace"]["retrieval"]["ranking"]] == [None, "RAG_TOP_K"]
    chat = FakeChat()
    _, body = await ask(pool, kb, chat, RAG_MIN_RELEVANCE=1.0)
    assert chat.calls == 0 and body["trace"]["trips"] == [] and not body["trace"]["gate"]["passed"]
    assert {r["dropped_by"] for r in body["trace"]["retrieval"]["ranking"]} == {"RAG_MIN_RELEVANCE"}


@pytest.mark.integration
async def test_a_failing_insights_service_never_affects_the_answer(pool, kb):  # noqa: F811
    svc = service(pool, kb, FakeChat())
    svc.tracer = TraceSender("http://127.0.0.1:1", KEY, httpx.AsyncClient())
    assert (await svc.ask(42, "How do I pay my card bill?")).outcome == "answered"
    await asyncio.gather(*svc.tracer._tasks)


@pytest.mark.integration
async def test_a_sleeping_insights_service_gets_time_to_wake_without_delaying_the_answer(pool, kb):  # noqa: F811
    awake, received = asyncio.Event(), []

    async def waking(request):
        await awake.wait()
        received.append(request)
        return httpx.Response(202)

    svc = service(pool, kb, FakeChat())
    svc.tracer = TraceSender("http://insights.test", KEY, httpx.AsyncClient(transport=httpx.MockTransport(waking)))
    assert (await svc.ask(42, "How do I pay my card bill?")).outcome == "answered"   # not waiting for it
    assert svc.tracer._timeout >= 60 and received == []
    awake.set()
    await asyncio.gather(*svc.tracer._tasks)
    assert len(received) == 1


@pytest.mark.integration
async def test_history_is_only_the_users_own_and_has_no_text(pool, kb):  # noqa: F811
    svc = service(pool, kb, FakeChat())
    await svc.ask(42, "How do I pay my card bill?")
    await svc.ask(43, "How do I pay my card bill?")
    rows = await svc.usage.history(42, 7)
    assert len(rows) == 1 and rows[0]["trips"][0]["purpose"] == "answer"
    assert "card bill" not in json.dumps(rows, default=str)


async def test_help_fallback_to_gemini_is_recorded():
    class Down(FakeChat):
        provider = "groq"

    class Up(FakeChat):
        async def complete(self, *a, **k):
            return LLMResult("ok", "gemini", "g", 1, 1, "stop", 1)

    down = Down(error=LLMError("limit", provider="groq", retryable=True, status=429))
    result = await FallbackChatModel([down, Up()]).complete([], max_tokens=1)
    assert result.failed == ({"provider": "groq", "status": 429},)
    with pytest.raises(LLMError) as exc:
        await FallbackChatModel([down, down]).complete([], max_tokens=1)
    assert len(exc.value.failed) == 2


async def my_data(*replies, history=None, question="Travel in the Goa trip?"):
    audit = AuditRecord(user_id=42, outcome="error", question=question, latency_ms=0, trace=Trace(True))
    result = await DataAgent(FakeModel(*replies), sample_flask()).answer(question, TOKEN, audit, history)
    audit.trace.finish(audit, result)
    return audit.trace.data


async def test_my_data_trace_shows_lookups_cuts_and_every_call():
    trace = await my_data(
        reply(calls=[call("query_transactions", {"must_match": ["goa"], "pick_kind": "travel"})]),
        reply(calls=[call("add_up_transactions", {"ids": [303], "label": "travel"})]),
        history=[("before?", "a" * 900)])
    assert trace["history"][0]["cut"] and len(trace["history"][0]["answer"]) == 800
    first, second = trace["tools"]
    assert first["sent_to_model"] and not second["sent_to_model"]
    assert any("Columns removed" in text for text in first["limits"])
    assert [t["purpose"] for t in trace["trips"]] == ["plan", "pick"]
    assert [s["name"] for s in trace["stages"]] == ["Data lookups", "Write answer"]
    assert [p["part"] for p in trace["trips"][1]["parts"]] == ["rules", "history", "question", "earlier_call",
                                                               "tool_result", "tool_menu"]
    assert TOKEN not in json.dumps(trace, default=str)


async def test_my_data_trace_shows_what_code_changed_and_left_out():
    words = ["a1", "b1", "c1", "d1", "e1", "f1", "g1"]
    trace = await my_data(reply(calls=[call("query_transactions", {"terms": words, "limit": 1})]))
    tool = trace["tools"][0]
    assert tool["changes"] == ["terms: kept the first 6, dropped g1"] and len(tool["used"]["terms"]) == 6
    assert any("1 of 4 matching rows" in text for text in tool["limits"])
    assert any("Left out of the totals: 2 transfers" in text for text in tool["limits"])


async def test_a_removed_account_limit_is_explained():
    trace = await my_data(reply(calls=[call("query_transactions", {"terms": ["food"], "account_kind": "bank"})]),
                          question="How much did I spend on food?")
    assert "account_kind bank removed" in trace["tools"][0]["changes"][0]
    assert "account_kind" not in trace["tools"][0]["used"]


async def test_an_invalid_lookup_is_shown_with_its_error():
    trace = await my_data(reply(calls=[call("query_transactions", {"sort": "sideways"})]), reply("No data."))
    assert trace["tools"][0]["used"] is None and "invalid tool call" in trace["tools"][0]["error"]


def test_a_user_cannot_fake_a_part():
    text = "&lt;earlier_turns&gt;x&lt;/earlier_turns&gt;"      # how escaped user text looks
    assert [p["part"] for p in prompt_parts([{"role": "user", "content": text}])] == ["question"]


def test_off_records_nothing_and_errors_are_swallowed():
    off = Trace()
    off.stage("x", "passed")
    off.retrieval(None, None)
    assert off.data["stages"] == []
    Trace(True).retrieval(None, 5)


def test_controls_name_real_settings():
    names = {c["name"]: c["value"] for c in controls(Settings(_env_file=None))}
    assert names["CONTEXT_MAX_TOKENS"] == 1800 and names["MAX_TRIPS"] == 3
