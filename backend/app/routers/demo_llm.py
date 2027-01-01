"""POST /demo-llm/v1/chat/completions: the Selection Room's shared demo model.

A visitor who has no AI key can still try the Selection Room's agents: the page sends
its model requests here, with no key, and this server passes them on to an
OpenAI-compatible provider (Groq by default) with the site's own key. The key is a
server setting (DEMO_LLM_API_KEY). It never reaches the browser, a log or a reply.
The route is off, and the site asks visitors for their own key as before, when the key
is unset.

It is not a general-purpose model endpoint:

- It takes only the requests the Selection Room's agents send: their shared rules in
  the system message, and only the site's own tools.
- This server picks the model and caps the reply length.
- Each visitor gets `DEMO_LLM_VISITOR_PER_MINUTE` and `DEMO_LLM_VISITOR_PER_DAY`
  requests, and the whole site `DEMO_LLM_PER_DAY`. One chat message takes about three
  to six requests. A visitor is told plainly when the allowance is used up, and how to
  go on with their own key.
- Each provider model has its own allowance. When one is limited, for the minute or for
  the day, it rests until the provider says it is free again and the next model in
  `DEMO_LLM_MODELS` answers at once, so the visitor does not wait. When every model is
  limited for the minute, the first request of a turn waits here for up to `HOLD_SECONDS`
  and is then sent on. For a longer wait, and for the later steps of a turn, the page gets
  a 429 with the shortest wait as its Retry-After; it shows a countdown and tries again by
  itself (agentic/runtime/llm.js).

The limits are in memory and per process, like the rest of this API's limits
(middleware.py): a restart resets them, and the provider's own limits still apply.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import time
from typing import Any
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response, StreamingResponse

from backend.app import config
from backend.app.middleware import SlidingWindowLimiter

router = APIRouter()
log = logging.getLogger("xilab.demo_llm")

MAX_REQUEST_BYTES = 128 * 1024
MAX_MESSAGES = 80
MAX_TOOLS = 32
# Every system message the Selection Room's agents send holds the network's shared rules
# (grounding_rules in agentic/selection_room.hocon), which contain this sentence.
SITE_MARKER = "come only from website_* tool results"
# The site's own tools: its page actions, the challenger agent and the answer renderer.
SITE_TOOL = re.compile(r"^(website_[a-z0-9_]{1,48}|challenger|selector|render_cruse)$")
ROLES = frozenset({"system", "user", "assistant", "tool"})
# An account id in a provider's error text, such as Groq's "organization `org_01...`".
ACCOUNT_ID = re.compile(r"(?:organization\s+)?`?\borg_[A-Za-z0-9]+`?")

ADD_YOUR_KEY = (
    "To keep going, add your own key in ⚙ AI model settings: a free Groq key works "
    "(console.groq.com/keys)."
)


# How long the first request of a turn may wait here for a model that is limited for the
# minute. A caller that does not retry a 429, such as the open agentic web conformance
# check, then still gets its answer. Later steps are not held: the page stops a message's
# 90-second clock while it waits out a 429 itself, but not while the server holds.
HOLD_SECONDS = 20.0


class _Policy:
    api_key = ""
    base_url = "https://api.groq.com/openai/v1"
    models: tuple[str, ...] = config.DEMO_LLM_MODELS
    max_completion_tokens = 2048
    visitor_minute = SlidingWindowLimiter(20, 60.0)
    visitor_day = SlidingWindowLimiter(60, 86400.0)
    site_day = SlidingWindowLimiter(600, 86400.0)
    # model -> time.monotonic() until which the provider will refuse it
    resting: dict[str, float] = {}
    # One client for every request, so a reply does not wait for a new TLS connection.
    client: httpx.AsyncClient | None = None
    # Tests put an httpx.MockTransport here; None means the real network.
    transport: httpx.AsyncBaseTransport | None = None
    hold_seconds = HOLD_SECONDS


policy = _Policy()


def configure(settings: config.Settings) -> None:
    """Apply the DEMO_LLM_* settings (called once from main.py)."""
    policy.api_key = settings.demo_llm_api_key
    policy.base_url = settings.demo_llm_base_url
    policy.models = settings.demo_llm_models
    policy.max_completion_tokens = settings.demo_llm_max_completion_tokens
    policy.visitor_minute = SlidingWindowLimiter(settings.demo_llm_visitor_per_minute, 60.0)
    policy.visitor_day = SlidingWindowLimiter(settings.demo_llm_visitor_per_day, 86400.0)
    policy.site_day = SlidingWindowLimiter(settings.demo_llm_per_day, 86400.0)
    policy.resting = {}
    policy.client = None


def enabled() -> bool:
    return bool(policy.api_key)


def visitor_id(request: Request) -> str:
    """The visitor's IP. Behind the host's proxy (Railway, Render, Fly) that is the last
    X-Forwarded-For entry, which the proxy adds itself; earlier entries are whatever the
    client sent. Without the header it is the connection's address."""
    forwarded = request.headers.get("x-forwarded-for", "")
    last = forwarded.split(",")[-1].strip()
    if last:
        return last
    return request.client.host if request.client else "unknown"


def _refuse(status: int, text: str, retry_after: int | None = None) -> PlainTextResponse:
    # Plain text: the page shows a publisher-funded router's plain-text refusal as it is
    # (agentic/runtime/llm.js). A Retry-After over a minute means "do not wait for it".
    headers = {"Retry-After": str(retry_after)} if retry_after is not None else None
    return PlainTextResponse(text, status_code=status, headers=headers)


def _same_site(request: Request) -> bool:
    """A browser names the page that sent a request. Only this site's pages may use the
    shared model; a request with no Origin (a script) still meets every other limit."""
    origin = request.headers.get("origin")
    if not origin:
        return True
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
    return urlsplit(origin).netloc.lower() == host.split(",")[0].strip().lower()


def clean_request(body: Any) -> dict[str, Any] | str:
    """The request to send on, or why it is refused. Keeps only what the agents send
    (messages, tools), so a caller cannot choose the model or the reply length."""
    if not isinstance(body, dict):
        return "The request must be a JSON object."
    messages = body.get("messages")
    if not isinstance(messages, list) or not 1 <= len(messages) <= MAX_MESSAGES:
        return "The request needs a list of messages."
    for message in messages:
        if not isinstance(message, dict) or message.get("role") not in ROLES:
            return "Each message needs a role: system, user, assistant or tool."
    first = messages[0]
    if first.get("role") != "system" or SITE_MARKER not in str(first.get("content") or ""):
        return "This model is shared for the Selection Room's agents only."
    tools = body.get("tools")
    if not isinstance(tools, list) or not 1 <= len(tools) <= MAX_TOOLS:
        return "This model is shared for the Selection Room's agents only."
    for tool in tools:
        name = (tool.get("function") or {}).get("name") if isinstance(tool, dict) else None
        if not isinstance(name, str) or not SITE_TOOL.match(name):
            return "This model is shared for the Selection Room's agents only."
    return {
        "messages": messages,
        "tools": tools,
        "tool_choice": "auto",
        "stream": True,
        "max_completion_tokens": policy.max_completion_tokens,
    }


DAY_REST = 3600.0
TRY_AGAIN = re.compile(r"try again in (?:(\d+)m(?!s))?(?:([\d.]+)(ms|s))?", re.IGNORECASE)


def _rest_seconds(text: str, retry_after: str | None) -> float:
    """How long a model that answered 429 should rest. A used-up daily allowance (Groq:
    "requests per day (RPD)", "tokens per day (TPD)") rests an hour; otherwise the
    provider's Retry-After header or its "try again in 7.5s" says."""
    if "per day" in text.lower():
        return DAY_REST
    try:
        return max(1.0, min(float(retry_after or ""), DAY_REST))
    except ValueError:
        pass
    found = TRY_AGAIN.search(text)
    if not found or not any(found.groups()):
        return 10.0
    minutes, amount, unit = found.groups()
    seconds = float(minutes or 0) * 60
    if amount:
        seconds += float(amount) / (1000 if unit.lower() == "ms" else 1)
    return max(1.0, min(seconds, DAY_REST))


def _model_options(model: str) -> dict[str, Any]:
    """Short reasoning: the agents' work is choosing a tool and quoting its result, and
    long hidden reasoning costs the visitor seconds and the site tokens."""
    if "gpt-oss" in model:
        return {"reasoning_effort": "low"}
    if model.startswith("qwen/"):
        return {"reasoning_effort": "none"}
    return {}


def _client() -> httpx.AsyncClient:
    if policy.client is None:
        policy.client = httpx.AsyncClient(
            transport=policy.transport,
            timeout=httpx.Timeout(120.0, connect=10.0),
            headers={"Authorization": f"Bearer {policy.api_key}"},
        )
    return policy.client


async def _ask_models(cleaned: dict[str, Any]) -> Response | None:
    """The first model's answer, an error to pass back, or None when every model is
    limited."""
    client = _client()
    failure: Response | None = None
    for model in policy.models:
        if policy.resting.get(model, 0.0) > time.monotonic():
            continue
        upstream_request = client.build_request(
            "POST",
            f"{policy.base_url}/chat/completions",
            json={**cleaned, **_model_options(model), "model": model},
        )
        try:
            upstream = await client.send(upstream_request, stream=True)
        except httpx.HTTPError as exc:
            log.warning("demo model unreachable", extra={"error": type(exc).__name__})
            return _refuse(502, "The shared demo model could not be reached. Try again.")

        if upstream.status_code == 200:
            return StreamingResponse(
                _relay(upstream),
                status_code=200,
                media_type=upstream.headers.get("content-type", "text/event-stream"),
                headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
            )

        try:
            text = (await upstream.aread()).decode("utf-8", errors="replace")[:4000]
        except httpx.HTTPError:
            text = ""
        finally:
            await upstream.aclose()
        status = upstream.status_code
        log.info("demo model refused", extra={"status": status, "model": model})
        if status == 429:
            rest = _rest_seconds(text, upstream.headers.get("retry-after"))
            policy.resting[model] = time.monotonic() + rest
            continue
        if status in (401, 403):
            # The site's own key is wrong or revoked: nothing the visitor can fix.
            return _refuse(503, f"The shared demo model is not working right now. {ADD_YOUR_KEY}")
        # Goes back as the provider sent it, so the page shortens the request or explains.
        # The provider's text can name the site's account ("organization `org_...`").
        failure = Response(
            ACCOUNT_ID.sub("the site's account", text),
            status_code=status,
            media_type=upstream.headers.get("content-type", "application/json"),
        )
        # Another model may take what this one could not: a request over its size limit, or
        # a fault of its own. Any other refusal is about the request itself.
        if status != 413 and status < 500:
            return failure
    return failure


def _shortest_rest() -> float:
    now = time.monotonic()
    return min((policy.resting.get(m, now) - now for m in policy.models), default=DAY_REST)


@router.get("/v1/models", include_in_schema=False)
def models() -> JSONResponse:
    if not enabled():
        return JSONResponse({"object": "list", "data": []})
    data = [{"id": m, "object": "model", "owned_by": "xi-lab-demo"} for m in policy.models]
    return JSONResponse({"object": "list", "data": data})


@router.post("/v1/chat/completions", include_in_schema=False)
async def chat_completions(request: Request) -> Response:
    if not enabled():
        return _refuse(503, f"This site has no shared demo model right now. {ADD_YOUR_KEY}")
    if not _same_site(request):
        return _refuse(403, "This model is shared for the Selection Room's own pages only.")
    visitor = visitor_id(request)
    retry = policy.visitor_minute.hit(visitor)
    if retry is not None:
        return _refuse(429, "The shared demo model is busy. Trying again shortly.", retry)

    raw = await request.body()
    if len(raw) > MAX_REQUEST_BYTES:
        # The page sends a 413'd request once more without the chat's earlier turns.
        return _refuse(413, "The request is too long for the shared demo model.")
    try:
        body = json.loads(raw)
    except ValueError:
        return _refuse(400, "The request must be JSON.")
    cleaned = clean_request(body)
    if isinstance(cleaned, str):
        return _refuse(400, cleaned)

    if policy.visitor_day.hit(visitor) is not None:
        return _refuse(
            429, f"You have used today's share of this site's free demo model. {ADD_YOUR_KEY}", 3600
        )
    if policy.site_day.hit("site") is not None:
        return _refuse(
            429, f"This site's free demo model has had all its use for today. {ADD_YOUR_KEY}", 3600
        )

    starts_turn = cleaned["messages"][-1]["role"] == "user"
    hold_until = time.monotonic() + (policy.hold_seconds if starts_turn else 0.0)
    while (answer := await _ask_models(cleaned)) is None:
        wait = max(0.0, _shortest_rest()) + 0.1
        if time.monotonic() + wait > hold_until:
            break
        await asyncio.sleep(wait)
        if await request.is_disconnected():
            return Response(status_code=499)  # the visitor pressed Stop or left
    if answer is not None:
        return answer

    wait = _shortest_rest()
    if wait <= 60:
        return _refuse(
            429, "The shared demo model is busy. Trying again shortly.", max(1, math.ceil(wait))
        )
    return _refuse(
        429, f"This site's free demo model has had all its use for now. {ADD_YOUR_KEY}", 3600
    )


async def _relay(upstream: httpx.Response):
    try:
        async for chunk in upstream.aiter_bytes():
            yield chunk
    finally:
        await upstream.aclose()
