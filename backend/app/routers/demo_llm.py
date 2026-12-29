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
- When the provider says a model's daily allowance is used up, the next model in
  `DEMO_LLM_MODELS` takes over. A per-minute limit is passed back as it is, with its
  Retry-After, and the page waits and tries again by itself (agentic/runtime/llm.js).

The limits are in memory and per process, like the rest of this API's limits
(middleware.py): a restart resets them, and the provider's own limits still apply.
"""

from __future__ import annotations

import json
import logging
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


class _Policy:
    api_key = ""
    base_url = "https://api.groq.com/openai/v1"
    models: tuple[str, ...] = ("openai/gpt-oss-120b", "openai/gpt-oss-20b")
    max_completion_tokens = 2048
    visitor_minute = SlidingWindowLimiter(20, 60.0)
    visitor_day = SlidingWindowLimiter(60, 86400.0)
    site_day = SlidingWindowLimiter(600, 86400.0)
    # model -> time.monotonic() until which the provider's daily allowance is used up
    exhausted: dict[str, float] = {}
    # Tests put an httpx.MockTransport here; None means the real network.
    transport: httpx.AsyncBaseTransport | None = None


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
    policy.exhausted = {}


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


def _used_up_for_the_day(text: str) -> bool:
    """True when a provider's 429 is about a daily allowance (Groq: "requests per day
    (RPD)", "tokens per day (TPD)"), not a per-minute one."""
    return "per day" in text.lower()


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

    client = httpx.AsyncClient(
        transport=policy.transport,
        timeout=httpx.Timeout(120.0, connect=10.0),
        headers={"Authorization": f"Bearer {policy.api_key}"},
    )
    try:
        for model in policy.models:
            if policy.exhausted.get(model, 0.0) > time.monotonic():
                continue
            upstream_request = client.build_request(
                "POST", f"{policy.base_url}/chat/completions", json={**cleaned, "model": model}
            )
            try:
                upstream = await client.send(upstream_request, stream=True)
            except httpx.HTTPError as exc:
                log.warning("demo model unreachable", extra={"error": type(exc).__name__})
                await client.aclose()
                return _refuse(502, "The shared demo model could not be reached. Try again.")

            if upstream.status_code == 200:
                return StreamingResponse(
                    _relay(upstream, client),
                    status_code=200,
                    media_type=upstream.headers.get("content-type", "text/event-stream"),
                    headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
                )

            text = (await upstream.aread()).decode("utf-8", errors="replace")[:4000]
            await upstream.aclose()
            status = upstream.status_code
            log.info("demo model refused", extra={"status": status, "model": model})
            if status == 429 and _used_up_for_the_day(text):
                policy.exhausted[model] = time.monotonic() + 3600.0
                continue
            if status in (401, 403):
                # The site's own key is wrong or revoked: nothing the visitor can fix.
                await client.aclose()
                return _refuse(
                    503, f"The shared demo model is not working right now. {ADD_YOUR_KEY}"
                )
            # Anything else (a per-minute 429, a 413, a 5xx, a 400 about the request) goes
            # back as the provider sent it, so the page waits, shortens or explains.
            # The provider's text can name the site's account ("organization `org_...`").
            text = ACCOUNT_ID.sub("the site's account", text)
            headers = {}
            if upstream.headers.get("retry-after"):
                headers["Retry-After"] = upstream.headers["retry-after"]
            await client.aclose()
            return Response(
                text,
                status_code=status,
                headers=headers,
                media_type=upstream.headers.get("content-type", "application/json"),
            )
        await client.aclose()
        return _refuse(
            429, f"This site's free demo model has had all its use for now. {ADD_YOUR_KEY}", 3600
        )
    except BaseException:
        await client.aclose()
        raise


async def _relay(upstream: httpx.Response, client: httpx.AsyncClient):
    try:
        async for chunk in upstream.aiter_bytes():
            yield chunk
    finally:
        await upstream.aclose()
        await client.aclose()
