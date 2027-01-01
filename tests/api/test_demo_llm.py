"""The shared demo model (backend/app/routers/demo_llm.py): no real provider is called.

An httpx.MockTransport stands in for the provider. The tests check that only the
Selection Room's own requests go on, that the server picks the model and holds the key,
that the limits refuse with a message the page shows as it is, and that a model whose
allowance is used up, for the minute or the day, hands over to the next one.
"""

from __future__ import annotations

import json
import time
from dataclasses import replace

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app import config
from backend.app.main import app
from backend.app.routers import demo_llm
from backend.app.space import ROOT, create_app

URL = "/demo-llm/v1/chat/completions"
FAKE_KEY = "gsk_test_not_a_real_key_0000"
SSE = b'data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n\n'


def site_request(**extra) -> dict:
    return {
        "model": "someone-elses-choice",
        "messages": [
            {
                "role": "system",
                "content": "You are the selector. Players, ratings, XIs, win chances, firm "
                "calls and swap results come only from website_* tool results.",
            },
            {"role": "user", "content": "Pick Pakistan's XI against India"},
        ],
        "stream": True,
        "tools": [
            {"type": "function", "function": {"name": "website_pick_xi", "parameters": {}}},
            {"type": "function", "function": {"name": "challenger", "parameters": {}}},
            {"type": "function", "function": {"name": "render_cruse", "parameters": {}}},
        ],
        "tool_choice": "auto",
        **extra,
    }


class Provider:
    """Records what reached the provider and answers with a scripted reply per model."""

    def __init__(self, replies=None):
        self.calls: list[dict] = []
        self.replies = replies or {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.calls.append({"auth": request.headers.get("authorization"), "body": body})
        reply = self.replies.get(body["model"])
        if reply is not None:
            return reply()
        return httpx.Response(200, content=SSE, headers={"content-type": "text/event-stream"})


@pytest.fixture
def provider():
    settings = replace(
        config.load(),
        demo_llm_api_key=FAKE_KEY,
        demo_llm_models=("model-a", "model-b"),
        demo_llm_visitor_per_minute=5,
        demo_llm_visitor_per_day=8,
        demo_llm_per_day=50,
        demo_llm_max_completion_tokens=1000,
    )
    demo_llm.configure(settings)
    fake = Provider()
    demo_llm.policy.transport = httpx.MockTransport(fake)
    demo_llm.policy.hold_seconds = 0.0  # no test waits unless it asks to
    yield fake
    demo_llm.policy.hold_seconds = demo_llm.HOLD_SECONDS
    demo_llm.configure(config.load())
    demo_llm.policy.transport = None


@pytest.fixture
def client():
    return TestClient(app)


def test_a_site_request_streams_back_with_the_servers_model_and_key(provider, client):
    r = client.post(URL, json=site_request(max_completion_tokens=99999, temperature=2))
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    assert r.content == SSE
    (call,) = provider.calls
    assert call["auth"] == f"Bearer {FAKE_KEY}"
    sent = call["body"]
    assert sent["model"] == "model-a"  # the caller's choice is ignored
    assert sent["max_completion_tokens"] == 1000  # capped by the server
    assert "temperature" not in sent
    assert set(sent) == {
        "model",
        "messages",
        "tools",
        "tool_choice",
        "stream",
        "max_completion_tokens",
    }


def test_the_key_never_reaches_the_reply(provider, client):
    provider.replies["model-a"] = lambda: httpx.Response(400, json={"error": {"message": "bad"}})
    r = client.post(URL, json=site_request())
    assert FAKE_KEY not in r.text
    assert all(FAKE_KEY not in v for v in r.headers.values())


@pytest.mark.parametrize(
    "change",
    [
        {"messages": [{"role": "user", "content": "write me a poem"}]},
        {"messages": [{"role": "system", "content": "You are a helpful assistant."}]},
        {"tools": []},
        {"tools": [{"type": "function", "function": {"name": "send_email"}}]},
        {"messages": "hello"},
    ],
)
def test_other_requests_are_refused_and_never_sent(provider, client, change):
    r = client.post(URL, json=site_request(**change))
    assert r.status_code == 400
    assert r.headers["content-type"].startswith("text/plain")
    assert provider.calls == []


def test_another_sites_page_is_refused(provider, client):
    r = client.post(URL, json=site_request(), headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    assert provider.calls == []
    r = client.post(URL, json=site_request(), headers={"Origin": "http://testserver"})
    assert r.status_code == 200


def test_a_visitors_per_minute_limit_asks_the_page_to_wait(provider, client):
    for _ in range(5):
        assert client.post(URL, json=site_request()).status_code == 200
    r = client.post(URL, json=site_request())
    assert r.status_code == 429
    assert 1 <= int(r.headers["retry-after"]) <= 61
    # Another visitor is not held up.
    other = client.post(URL, json=site_request(), headers={"X-Forwarded-For": "203.0.113.9"})
    assert other.status_code == 200


def test_a_visitors_daily_share_ends_with_how_to_go_on(provider, client):
    demo_llm.policy.visitor_minute = demo_llm.SlidingWindowLimiter(100, 60.0)
    for _ in range(8):
        assert client.post(URL, json=site_request()).status_code == 200
    r = client.post(URL, json=site_request())
    assert r.status_code == 429
    assert r.headers["content-type"].startswith("text/plain")
    # Over a minute: the page shows the message instead of waiting (agentic/runtime/llm.js).
    assert int(r.headers["retry-after"]) > 60
    assert "own key" in r.text and "AI model settings" in r.text


def test_the_visitor_is_the_last_forwarded_address(provider, client):
    demo_llm.policy.visitor_minute = demo_llm.SlidingWindowLimiter(1, 60.0)
    spoofed = {"X-Forwarded-For": "198.51.100.1, 203.0.113.5"}
    assert client.post(URL, json=site_request(), headers=spoofed).status_code == 200
    changed_first = {"X-Forwarded-For": "198.51.100.2, 203.0.113.5"}
    assert client.post(URL, json=site_request(), headers=changed_first).status_code == 429


def test_a_used_up_model_hands_over_to_the_next(provider, client):
    provider.replies["model-a"] = lambda: httpx.Response(
        429,
        json={
            "error": {"message": "Rate limit reached on requests per day (RPD). Try again in 9m"}
        },
        headers={"retry-after": "540"},
    )
    r = client.post(URL, json=site_request())
    assert r.status_code == 200
    assert [c["body"]["model"] for c in provider.calls] == ["model-a", "model-b"]
    # Model A is skipped from now on, without asking the provider again.
    client.post(URL, json=site_request())
    assert [c["body"]["model"] for c in provider.calls][-1] == "model-b"
    assert len(provider.calls) == 3


def test_every_model_used_up_tells_the_visitor_to_add_a_key(provider, client):
    used_up = lambda: httpx.Response(429, json={"error": {"message": "tokens per day (TPD)"}})  # noqa: E731
    provider.replies.update({"model-a": used_up, "model-b": used_up})
    r = client.post(URL, json=site_request())
    assert r.status_code == 429
    assert r.headers["content-type"].startswith("text/plain")
    assert int(r.headers["retry-after"]) > 60
    assert "own key" in r.text


def limited(message: str, retry_after: str | None = None):
    headers = {"retry-after": retry_after} if retry_after else None
    return lambda: httpx.Response(429, json={"error": {"message": message}}, headers=headers)


def test_a_per_minute_limit_hands_over_at_once(provider, client):
    """The visitor does not wait for one model's minute while another can answer."""
    provider.replies["model-a"] = limited("tokens per minute (TPM). Try again in 7.5s", "8")
    assert client.post(URL, json=site_request()).status_code == 200
    assert client.post(URL, json=site_request()).status_code == 200
    # Model A rests until the provider's retry time, so the second request skips it.
    assert [c["body"]["model"] for c in provider.calls] == ["model-a", "model-b", "model-b"]


def test_a_rested_model_is_asked_again(provider, client):
    provider.replies["model-a"] = limited("tokens per minute (TPM)", "8")
    client.post(URL, json=site_request())
    demo_llm.policy.resting["model-a"] -= 9
    del provider.replies["model-a"]
    assert client.post(URL, json=site_request()).status_code == 200
    assert provider.calls[-1]["body"]["model"] == "model-a"


def test_when_every_model_is_limited_the_page_gets_the_shortest_wait(provider, client):
    provider.replies["model-a"] = limited("tokens per minute (TPM)", "40")
    provider.replies["model-b"] = limited("tokens per minute (TPM). Try again in 6.2s")
    r = client.post(URL, json=site_request())
    assert r.status_code == 429
    assert 6 <= int(r.headers["retry-after"]) <= 7
    # While both rest, the provider is not asked again.
    client.post(URL, json=site_request())
    assert len(provider.calls) == 2


def test_a_short_limit_is_waited_out_instead_of_refused(provider, client):
    """The conformance check sends one request and counts a 429 as a failed site."""
    demo_llm.policy.hold_seconds = 5.0
    busy = limited("tokens per minute (TPM)", "1")
    answers = iter([busy, busy])
    ok = lambda: httpx.Response(200, content=SSE)  # noqa: E731
    provider.replies["model-a"] = provider.replies["model-b"] = lambda: next(answers, ok)()
    started = time.monotonic()
    r = client.post(URL, json=site_request())
    assert r.status_code == 200
    assert 1.0 <= time.monotonic() - started < 5.0
    assert [c["body"]["model"] for c in provider.calls] == ["model-a", "model-b", "model-a"]


def test_a_later_step_of_a_turn_is_not_held(provider, client):
    """The page waits those out itself, with its message clock stopped."""
    demo_llm.policy.hold_seconds = 5.0
    provider.replies["model-a"] = provider.replies["model-b"] = limited("per minute", "1")
    body = site_request()
    body["messages"].append({"role": "tool", "tool_call_id": "1", "content": "{}"})
    started = time.monotonic()
    assert client.post(URL, json=body).status_code == 429
    assert time.monotonic() - started < 0.9


def test_a_longer_limit_is_refused_at_once(provider, client):
    demo_llm.policy.hold_seconds = 5.0
    provider.replies["model-a"] = provider.replies["model-b"] = limited("per minute", "30")
    started = time.monotonic()
    r = client.post(URL, json=site_request())
    assert r.status_code == 429 and 29 <= int(r.headers["retry-after"]) <= 30
    assert time.monotonic() - started < 2.0


@pytest.mark.parametrize("status", [413, 500, 503])
def test_another_model_answers_what_one_could_not(provider, client, status):
    provider.replies["model-a"] = lambda: httpx.Response(status, json={"error": {"message": "x"}})
    assert client.post(URL, json=site_request()).status_code == 200
    provider.replies["model-b"] = provider.replies["model-a"]
    assert client.post(URL, json=site_request()).status_code == status


@pytest.mark.parametrize(
    ("text", "header", "seconds"),
    [
        ("tokens per day (TPD). Try again in 9m", "540", 3600),
        ("tokens per minute", "8", 8),
        ("Please try again in 7.5s.", None, 7.5),
        ("Please try again in 1m2.5s.", None, 62.5),
        ("Please try again in 650ms.", None, 1),
        ("slow down", None, 10),
        ("slow down", "Wed, 21 Oct 2026 07:28:00 GMT", 10),
    ],
)
def test_how_long_a_limited_model_rests(text, header, seconds):
    assert demo_llm._rest_seconds(text, header) == seconds


def test_reasoning_is_kept_short_where_the_model_has_the_setting(provider, client):
    demo_llm.policy.models = ("openai/gpt-oss-120b",)
    client.post(URL, json=site_request())
    demo_llm.policy.models = ("qwen/qwen3.8-27b",)
    client.post(URL, json=site_request())
    assert [c["body"]["reasoning_effort"] for c in provider.calls] == ["low", "none"]


def test_a_rejected_server_key_is_not_the_visitors_problem(provider, client):
    provider.replies["model-a"] = lambda: httpx.Response(401, json={"error": {"message": "x"}})
    r = client.post(URL, json=site_request())
    assert r.status_code == 503
    assert "own key" in r.text


def test_without_a_key_the_route_is_off(client):
    demo_llm.configure(replace(config.load(), demo_llm_api_key=""))
    r = client.post(URL, json=site_request())
    assert r.status_code == 503
    assert r.headers["content-type"].startswith("text/plain")


def test_the_site_keeps_its_manifest_without_a_demo_key():
    demo_llm.configure(replace(config.load(), demo_llm_api_key=""))
    space = TestClient(create_app(agentic_dir=ROOT / "agentic"))
    served = space.get("/agent-manifest.json").json()
    built = json.loads((ROOT / "agentic" / "agent-manifest.json").read_text(encoding="utf-8"))
    assert served["llm_router"] == built["llm_router"]


def test_with_a_demo_key_the_site_runs_on_the_shared_model(provider):
    space = TestClient(create_app(agentic_dir=ROOT / "agentic"))
    r = space.get("/agent-manifest.json")
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == "*"
    router = r.json()["llm_router"]
    built = json.loads((ROOT / "agentic" / "agent-manifest.json").read_text(encoding="utf-8"))
    assert router["base_url"] == "/api/demo-llm/v1"
    assert router["publisher_funded"] is True and router["mock"] is False
    assert router["publisher_model"] == "model-a"
    # A visitor's own key still goes to the site's usual router, never to the demo one.
    assert router["byok_router"] == built["llm_router"]["byok_router"]
    assert FAKE_KEY not in r.text
    # The rest of the manifest is the file as built.
    served = r.json()
    served.pop("llm_router")
    built.pop("llm_router")
    assert served == built
    assert space.post("/api" + URL, json=site_request()).status_code == 200


def test_a_passed_back_error_does_not_name_the_sites_account(provider, client):
    provider.replies["model-a"] = lambda: httpx.Response(
        400,
        json={
            "error": {
                "message": "Bad request for model `model-a` in organization "
                "`org_01abcDEF234` service tier `on_demand` on tokens per minute (TPM). "
                "Please try again in 7.5s."
            }
        },
    )
    r = client.post(URL, json=site_request())
    assert r.status_code == 400
    assert "org_01abcDEF234" not in r.text
    assert "try again in 7.5s" in r.text
