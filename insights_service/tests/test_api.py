"""Access rules, storage limits and usage figures. Flask and the AI service are fakes."""

from datetime import date, datetime, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.store import TraceStore
from app.summary import summarise

KEY = "k" * 40
USERS = {"alice": 1, "bob": 2}


def row(**changes):
    return {"request_id": "r1", "created_at": "2026-12-27T05:00:00+00:00", "mode": "help", "outcome": "answered",
            "provider": "groq", "top_similarity": 0.7, "input_tokens": 900, "output_tokens": 100, "latency_ms": 800,
            "tools": [], "trips": [{"trip": 1, "purpose": "answer", "provider": "groq", "in": 900, "out": 100,
                                    "ok": True}], **changes}


class Upstream:
    def __init__(self):
        self.calls, self.flask_down, self.ai_down = [], False, False

    def __call__(self, request):
        self.calls.append(request)
        user = USERS.get(request.headers.get("Authorization", "").removeprefix("Bearer "))
        if request.url.port == 5000:
            if self.flask_down:
                raise httpx.ConnectError("down")
            return httpx.Response(200, json={"id": user}) if user else httpx.Response(401)
        if self.ai_down:
            raise httpx.ConnectError("down")
        return httpx.Response(200, json=[row()] if request.url.path.endswith("history") else {"requests_used": 3})


@pytest.fixture
def upstream():
    return Upstream()


@pytest.fixture
def client(upstream):
    with make(upstream) as c:
        yield c


def make(upstream, key=KEY, **settings):
    return TestClient(create_app(Settings(_env_file=None, INSIGHTS_SERVICE_KEY=key, **settings),
                                 httpx.MockTransport(upstream)))


def push(client, user_id=1, request_id="req-1", key=KEY, **trace):
    return client.post("/internal/traces", headers={"X-Service-Key": key} if key is not None else {},
                       json={"user_id": user_id, "request_id": request_id, "created_at": "2026-12-27T05:00:00Z",
                             "trace": {"question": "q?", "mode": "help", "trips": [{}], **trace}})


def as_user(name):
    return {"Authorization": f"Bearer {name}"}


def test_a_user_sees_their_own_trace(client):
    assert push(client).status_code == 202
    listed = client.get("/v1/traces", headers=as_user("alice"))
    assert [t["request_id"] for t in listed.json()] == ["req-1"] and listed.json()[0]["model_calls"] == 1
    assert listed.headers["cache-control"] == "no-store"
    assert client.get("/v1/traces/req-1", headers=as_user("alice")).json()["trace"]["question"] == "q?"


def test_a_user_can_never_reach_or_clear_another_users_trace(client):
    push(client, user_id=1)
    assert client.get("/v1/traces", headers=as_user("bob")).json() == []
    assert client.get("/v1/traces/req-1", headers=as_user("bob")).status_code == 404
    assert client.delete("/v1/traces", headers=as_user("bob")).status_code == 204
    assert len(client.get("/v1/traces", headers=as_user("alice")).json()) == 1
    client.delete("/v1/traces", headers=as_user("alice"))
    assert client.get("/v1/traces", headers=as_user("alice")).json() == []


@pytest.mark.parametrize("path", ["/v1/traces", "/v1/traces/req-1", "/v1/usage"])
@pytest.mark.parametrize("header", [{}, {"Authorization": "Basic x"}, {"Authorization": "Bearer nobody"},
                                    {"X-Service-Key": KEY}])
def test_reading_needs_a_valid_login(client, path, header):
    response = client.get(path, headers=header)
    assert response.status_code == 401 and response.json() == {"error": "Please log in to continue."}


def test_flask_down_lets_nobody_in(client, upstream):
    upstream.flask_down = True
    assert client.get("/v1/traces", headers=as_user("alice")).status_code == 503


@pytest.mark.parametrize("key", [None, "", "wrong", "é"])
def test_only_the_service_key_can_add_traces(client, key):
    response = client.post("/internal/traces", content=b"{}",
                           headers={"X-Service-Key": key.encode()} if key is not None else {})
    assert response.status_code == 401


@pytest.mark.parametrize("configured", ["", "short"])
def test_a_missing_or_short_configured_key_closes_the_door(upstream, configured):
    with make(upstream, key=configured) as c:
        assert push(c, key=configured).status_code == 401


def test_bad_and_oversized_traces_are_refused(upstream):
    with make(upstream, INSIGHTS_MAX_TRACE_BYTES=10_000) as c:
        assert push(c, answer="x" * 11_000).status_code == 413
        assert push(c, request_id="../x").status_code == 422


def test_usage_comes_from_the_ai_service_with_the_users_own_login(client, upstream):
    body = client.get("/v1/usage?days=7", headers=as_user("alice")).json()
    assert body["questions"] == 1 and body["today"] == {"requests_used": 3} and len(body["per_day"]) == 7
    ai_calls = [c for c in upstream.calls if c.url.port == 8001]
    assert len(ai_calls) == 2 and all(c.headers["Authorization"] == "Bearer alice" for c in ai_calls)


def test_usage_says_when_the_ai_service_is_down(client, upstream):
    upstream.ai_down = True
    assert client.get("/v1/usage", headers=as_user("alice")).status_code == 503


def test_only_the_frontend_origin_is_allowed(client):
    ask = {"Access-Control-Request-Method": "GET", "Access-Control-Request-Headers": "authorization"}
    ok = client.options("/v1/traces", headers={"Origin": "http://localhost:3000", **ask})
    bad = client.options("/v1/traces", headers={"Origin": "http://evil.test", **ask})
    assert ok.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert "access-control-allow-origin" not in bad.headers


def test_store_keeps_few_traces_for_a_limited_time():
    now = [0.0]
    store = TraceStore(per_user=2, max_users=2, ttl_seconds=100, clock=lambda: now[0])
    for i in range(3):
        store.add(1, {"request_id": f"r{i}"})
    assert [e["request_id"] for e in store.list(1)] == ["r2", "r1"]
    store.add(2, {"request_id": "a"})
    store.add(3, {"request_id": "b"})
    assert store.list(1) == []                    # the least recently active user makes room
    now[0] = 101
    assert store.list(2) == [] and store.list(3) == []


def test_summary_counts_days_in_india_time_and_shows_fallbacks():
    late = row(created_at=datetime(2026, 12, 26, 20, 0, tzinfo=timezone.utc).isoformat(), mode="my_data",
               input_tokens=0, output_tokens=0, outcome="refused_scope", latency_ms=200,
               trips=[{"trip": 1, "purpose": "plan", "provider": "groq", "ok": False, "status": 429},
                      {"trip": 1, "purpose": "plan", "provider": "gemini", "in": 50, "out": 5, "ok": True}])
    s = summarise([row(), late], 2, today=date(2026, 12, 27))
    assert s["per_day"] == [{"day": "2026-12-26", "help": 0, "my_data": 0, "tokens": 0},
                            {"day": "2026-12-27", "help": 1, "my_data": 1, "tokens": 1000}]   # 01:30 IST
    assert s["providers"] == [{"name": "gemini", "calls": 1, "failed": 0, "tokens": 55},
                              {"name": "groq", "calls": 2, "failed": 1, "tokens": 1000}]
    assert s["no_model_call"] == 1 and s["median_latency_ms"] == 500 and s["average_tokens"] == 500


def test_summary_of_nothing():
    s = summarise([], 7)
    assert s["questions"] == 0 and s["average_tokens"] == 0 and len(s["per_day"]) == 7
