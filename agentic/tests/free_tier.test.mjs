// Checks the edits that keep the agents working on a free model tier: waiting out a rate
// limit (HTTP 429) without spending the message's 90 seconds, and keeping each request
// small enough for 8,000 tokens a minute. No real provider is called: fetch is faked.
// Run from the repository root: node --test "agentic/tests/*.test.mjs"
import assert from "node:assert/strict";
import test from "node:test";
import { LlmClient, effortOptions, retryWaitMs } from "../runtime/llm.js";
import { DeadlineClock, rateLimitWaitHooks } from "../runtime/runner.js";
import { boundHistory } from "../runtime/engine.js";

class FakeProvider {
  constructor(responses) {
    this.responses = responses;
    this.calls = 0;
  }

  fetch = async () => {
    const r = this.responses[Math.min(this.calls, this.responses.length - 1)];
    this.calls += 1;
    return new Response(r.body ?? "{}", { status: r.status, headers: r.headers ?? {} });
  };
}

function withFetch(provider, fn) {
  const original = globalThis.fetch;
  globalThis.fetch = provider.fetch;
  return fn().finally(() => {
    globalThis.fetch = original;
  });
}

test("retryWaitMs reads every wait hint the providers send", () => {
  assert.equal(retryWaitMs("7", "", 0), 7500);
  assert.equal(retryWaitMs(null, "Rate limit reached. Please try again in 12.66s.", 0), 13160);
  assert.equal(retryWaitMs(null, "Please try again in 1m30.5s", 0), 91000);
  assert.equal(retryWaitMs(null, "Please try again in 250ms", 0), 750);
  assert.equal(retryWaitMs(null, '{"error":{"details":[{"retryDelay":"20s"}]}}', 0), 20500);
  const at = new Date(Date.now() + 5000).toUTCString();
  const fromDate = retryWaitMs(at, "", 0);
  assert.ok(fromDate > 3000 && fromDate <= 5500, String(fromDate));
  // No hint: back off 2 s, 4 s, 8 s, 16 s, and no further.
  assert.deepEqual([0, 1, 2, 3, 4].map((a) => retryWaitMs(null, "busy", a)), [2000, 4000, 8000, 16000, 16000]);
});

test("a 429 is retried after the wait the provider asks for, and the wait is reported", async () => {
  const provider = new FakeProvider([
    { status: 429, body: "Please try again in 0.01s" },
    { status: 200, body: '{"ok":true}' },
  ]);
  const updates = [];
  const client = new LlmClient({ baseUrl: "https://example.test", apiKey: "k", trace: { update: (_s, u) => updates.push(u) } });
  const events = [];
  const hooks = { pause: () => events.push("pause"), resume: (ms) => events.push(["resume", ms >= 0]) };
  const resp = await withFetch(provider, () => client._fetchWithRetry("https://example.test", {}, "span", undefined, hooks));
  assert.equal(resp.status, 200);
  assert.equal(provider.calls, 2);
  assert.deepEqual(events, ["pause", ["resume", true]]);
  assert.equal(updates[0].httpStatus, 429);
  assert.equal(updates[0].waitMs, 510);
  assert.equal(updates.at(-1).waitMs, 0);
});

test("errors that a retry cannot fix are returned at once", async () => {
  for (const status of [400, 401, 404, 413]) {
    const provider = new FakeProvider([{ status, body: "no" }]);
    const client = new LlmClient({ baseUrl: "https://example.test", apiKey: "k" });
    const resp = await withFetch(provider, () => client._fetchWithRetry("https://example.test", {}, null));
    assert.equal(resp.status, status);
    assert.equal(provider.calls, 1, `status ${status} must not be retried`);
  }
});

test("a wait longer than a minute is not attempted: the visitor sees the error instead", async () => {
  const provider = new FakeProvider([{ status: 429, body: "Please try again in 2m0s" }]);
  const client = new LlmClient({ baseUrl: "https://example.test", apiKey: "k" });
  const resp = await withFetch(provider, () => client._fetchWithRetry("https://example.test", {}, null));
  assert.equal(resp.status, 429);
  assert.equal(provider.calls, 1);
});

test("retries stop after six, and the last error is returned", async () => {
  const provider = new FakeProvider([{ status: 503, headers: { "retry-after": "0" } }]);
  const client = new LlmClient({ baseUrl: "https://example.test", apiKey: "k" });
  const resp = await withFetch(provider, () => client._fetchWithRetry("https://example.test", {}, null));
  assert.equal(resp.status, 503);
  assert.equal(provider.calls, 7);
});

test("stopping the message during a wait ends the wait at once", async () => {
  const provider = new FakeProvider([{ status: 429, body: "Please try again in 30s" }]);
  const client = new LlmClient({ baseUrl: "https://example.test", apiKey: "k" });
  const controller = new AbortController();
  const started = Date.now();
  setTimeout(() => controller.abort(new Error("stopped")), 20);
  await assert.rejects(
    withFetch(provider, () => client._fetchWithRetry("https://example.test", {}, null, controller.signal)),
    /stopped/,
  );
  assert.ok(Date.now() - started < 2000);
});

test("a rate-limit wait does not count against the message's 90 seconds", async () => {
  const composition = { deadline: Date.now() + 60 };
  const clock = new DeadlineClock(composition);
  composition.clock = clock;
  const hooks = rateLimitWaitHooks(composition);
  const before = composition.deadline;
  hooks.pause();
  await new Promise((r) => setTimeout(r, 120));
  // Paused past the old deadline: the clock must not have fired.
  assert.equal(clock.signal.aborted, false);
  hooks.resume(120);
  assert.equal(composition.deadline, before + 120);
  assert.equal(clock.signal.aborted, false);
  clock.end();
  assert.equal(rateLimitWaitHooks({}), null);
});

test("the model gets a short history, and the stored one is unchanged", () => {
  const long = "x".repeat(5000);
  const history = Array.from({ length: 20 }, (_, i) => ({ role: i % 2 ? "assistant" : "user", content: `${i} ${long}` }));
  const bounded = boundHistory(history);
  assert.equal(bounded.length, 6);
  assert.ok(bounded[0].content.startsWith("14 "));
  for (const m of bounded) assert.ok(m.content.length < 1300, String(m.content.length));
  assert.ok(bounded[0].content.endsWith("… (shortened)"));
  assert.equal(history[0].content.length, 5000 + 2);
  assert.equal(history.length, 20);
  // Short messages pass through as they are.
  const short = [{ role: "user", content: "hi" }];
  assert.deepEqual(boundHistory(short), short);
});

test("a short presentation tail is kept and a long one dropped", () => {
  const body = "y".repeat(2000);
  const shortTail = `\n\nCRUSE presentation turn:${"{}".repeat(100)}`;
  const longTail = `\n\nCRUSE presentation turn:${"z".repeat(3000)}`;
  const [kept] = boundHistory([{ role: "assistant", content: body + shortTail }]);
  assert.ok(kept.content.endsWith(shortTail));
  const [dropped] = boundHistory([{ role: "assistant", content: body + longTail }]);
  assert.ok(!dropped.content.includes("CRUSE presentation turn:"));
});

test("a whole bounded chat fits in one free-tier request", () => {
  // Six maximal messages plus the selector's system prompt and tools (under 14,000
  // characters, checked in selection_room.test.mjs) stay under about 8,000 tokens.
  const history = Array.from({ length: 24 }, () => ({ role: "assistant", content: "w".repeat(9000) }));
  const chars = boundHistory(history).reduce((n, m) => n + m.content.length, 0);
  assert.ok(chars + 14000 < 8000 * 4, String(chars));
});

test("a request too large for the tier is sent once more without the earlier turns", async () => {
  const { dropEarlierTurns } = await import("../runtime/llm.js");
  const messages = [
    { role: "system", content: "rules" },
    { role: "user", content: "pick" },
    { role: "assistant", content: "the XI" },
    { role: "user", content: "publish" },
    { role: "assistant", content: null, tool_calls: [{ id: "1", function: { name: "s", arguments: "{}" } }] },
    { role: "tool", tool_call_id: "1", content: "{}" },
  ];
  const body = JSON.stringify({ model: "m", messages });
  const smaller = JSON.parse(dropEarlierTurns(body));
  assert.deepEqual(smaller.messages.map((m) => m.content), ["rules", "publish", null, "{}"]);
  assert.equal(smaller.model, "m");
  // Nothing earlier to drop, or not JSON: no second try.
  assert.equal(dropEarlierTurns(JSON.stringify({ messages: [messages[0], messages[3]] })), null);
  assert.equal(dropEarlierTurns("not json"), null);

  const sent = [];
  const original = globalThis.fetch;
  globalThis.fetch = async (_url, init) => {
    sent.push(JSON.parse(init.body).messages.length);
    return new Response("{}", { status: 413 });
  };
  try {
    const client = new LlmClient({ baseUrl: "https://example.test", apiKey: "k" });
    const resp = await client._fetchWithRetry("https://example.test", { body }, null);
    assert.equal(resp.status, 413);
  } finally {
    globalThis.fetch = original;
  }
  // Once in full, once shortened, then the error goes to the visitor.
  assert.deepEqual(sent, [6, 4]);
});

function sse(lines) {
  return new Response(lines.join("\n\n") + "\n\n", { status: 200, headers: { "Content-Type": "text/event-stream" } });
}
const START = 'data: {"choices":[{"index":0,"delta":{"role":"assistant","content":""}}]}';
const TOOL_USE_FAILED = 'event: error\ndata: {"error":{"message":"Failed to parse tool call arguments as JSON","type":"invalid_request_error","code":"tool_use_failed"}}';
const PICK = 'data: {"model":"m","choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"id":"c1","function":{"name":"website_pick_xi","arguments":"{}"}}]},"finish_reason":"tool_calls"}]}';

test("a tool call the provider could not parse is asked for again, and other stream errors are shown", async () => {
  const replies = [[START, TOOL_USE_FAILED], [START, PICK, "data: [DONE]"]];
  const original = globalThis.fetch;
  let calls = 0;
  globalThis.fetch = async () => sse(replies[Math.min(calls++, replies.length - 1)]);
  try {
    const client = new LlmClient({ baseUrl: "https://api.groq.com/openai/v1", apiKey: "k" });
    const res = await client.chat({ model: "openai/gpt-oss-20b", messages: [{ role: "user", content: "pick" }], tools: [] });
    assert.equal(calls, 2);
    assert.equal(res.toolCalls[0].function.name, "website_pick_xi");

    // Three broken tool calls in a row: the visitor reads why, not an empty answer.
    calls = 0;
    replies.splice(0, replies.length, [START, TOOL_USE_FAILED]);
    await assert.rejects(client.chat({ model: "m", messages: [{ role: "user", content: "pick" }] }), /wrote a tool call it could not read, three times/);
    assert.equal(calls, 3);

    // Any other error inside the stream is shown with the provider's reason, at once.
    calls = 0;
    replies.splice(0, replies.length, [START, 'event: error\ndata: {"error":{"message":"Service overloaded","type":"server_error"}}']);
    await assert.rejects(client.chat({ model: "m", messages: [{ role: "user", content: "hi" }] }), /api\.groq\.com stopped its reply: Service overloaded/);
    assert.equal(calls, 1);
  } finally {
    globalThis.fetch = original;
  }
});

test("a broken call to a tool that takes no arguments is used as the call it names", async () => {
  const { noArgumentCall } = await import("../runtime/llm.js");
  const none = { type: "object", properties: {}, additionalProperties: false };
  const tools = [
    { type: "function", function: { name: "website_pick_xi", parameters: none } },
    { type: "function", function: { name: "website_test_swap", parameters: { type: "object", properties: { out: {}, in: {} }, required: ["out", "in"] } } },
  ];
  // What gpt-oss-20b wrote: the right tool, with a made-up result as its arguments.
  const junk = '{"name": "website_pick_xi", "arguments": {"status":"succeeded","result":{"xi":[{"name":"Faisal Haider"},{"..." }]}}';
  assert.deepEqual(noArgumentCall(junk, tools).function, { name: "website_pick_xi", arguments: "{}" });
  // A tool with arguments, or one the model was not given, is never guessed.
  assert.equal(noArgumentCall('{"name": "website_test_swap", "arguments": {"out": "A", "in": ', tools), null);
  assert.equal(noArgumentCall('{"name": "website_publish_xi", "arguments": {}}', tools), null);
  assert.equal(noArgumentCall("", tools), null);

  const failed = JSON.stringify({ error: { message: "Failed to parse tool call arguments as JSON", code: "tool_use_failed", failed_generation: junk } });
  const original = globalThis.fetch;
  let calls = 0;
  globalThis.fetch = async () => {
    calls += 1;
    return sse([START, `event: error\ndata: ${failed}`]);
  };
  try {
    const client = new LlmClient({ baseUrl: "https://api.groq.com/openai/v1", apiKey: "k" });
    const res = await client.chat({ model: "openai/gpt-oss-20b", messages: [{ role: "user", content: "pick" }], tools });
    assert.equal(calls, 1, "no second request is needed");
    assert.equal(res.toolCalls[0].function.name, "website_pick_xi");
    assert.equal(res.toolCalls[0].function.arguments, "{}");
  } finally {
    globalThis.fetch = original;
  }
});

// The shared demo model (backend/app/routers/demo_llm.py): the server serves a manifest
// whose default router is a path on the site itself, paid for by the site.
test("a router given as a path on the site is the site's own, and a visitor's key goes elsewhere", async () => {
  const { fetchManifest } = await import("../runtime/remote.js");
  const { selectTopRouter, isPublisherFundedRouter } = await import("../runtime/engine.js");
  const original = globalThis.fetch;
  globalThis.fetch = async () => new Response(JSON.stringify({
    networks: [],
    llm_router: { base_url: "/api/demo-llm/v1", mock: false, publisher_funded: true, byok_router: "https://api.otari.ai/api/v1" },
  }), { status: 200, headers: { "Content-Type": "application/json" } });
  let manifest;
  try {
    ({ manifest } = await fetchManifest("https://xi.example/"));
  } finally {
    globalThis.fetch = original;
  }
  assert.equal(manifest.llm_router.base_url, "https://xi.example/api/demo-llm/v1");
  assert.equal(manifest.llm_router.byok_router, "https://api.otari.ai/api/v1");
  assert.equal(isPublisherFundedRouter(manifest, "https://xi.example/api/demo-llm/v1"), true);
  // No key: the site's route, with no key sent.
  assert.deepEqual(selectTopRouter(manifest, "", ""), { baseUrl: "https://xi.example/api/demo-llm/v1", mock: false, publisherFunded: true, upgradedToByok: false });
  // The visitor's own Groq key: their provider, never the site's route.
  const own = selectTopRouter(manifest, "https://api.groq.com/openai/v1", "gsk_visitor");
  assert.equal(own.baseUrl, "https://api.groq.com/openai/v1");
  assert.equal(own.publisherFunded, false);
  // A saved Provider URL equal to the site's route, with a key: byok_router instead.
  assert.equal(selectTopRouter(manifest, "https://xi.example/api/demo-llm/v1", "gsk_visitor").baseUrl, "https://api.otari.ai/api/v1");
});

test("when the shared model's allowance is used up, the visitor reads how to go on at once", async () => {
  const original = globalThis.fetch;
  let calls = 0;
  globalThis.fetch = async (_url, init) => {
    calls += 1;
    assert.equal(init.headers.Authorization, undefined);
    return new Response("You have used today's share of this site's free demo model. To keep going, add your own key in ⚙ AI model settings.", {
      status: 429, headers: { "Content-Type": "text/plain; charset=utf-8", "Retry-After": "3600" },
    });
  };
  try {
    const client = new LlmClient({ baseUrl: "https://xi.example/api/demo-llm/v1", publisherFunded: true });
    const started = Date.now();
    await assert.rejects(client.chat({ model: "m", messages: [{ role: "user", content: "pick" }] }), /add your own key in ⚙ AI model settings/);
    assert.equal(calls, 1);
    assert.ok(Date.now() - started < 2000);
  } finally {
    globalThis.fetch = original;
  }
});

/** Answer each request with the next function in `replies`, given the request. */
async function withReplies(replies, fn) {
  const original = globalThis.fetch;
  const sent = [];
  globalThis.fetch = (_url, init) => {
    sent.push(JSON.parse(init.body));
    return replies[Math.min(sent.length, replies.length) - 1](init);
  };
  try {
    await fn(sent);
  } finally {
    globalThis.fetch = original;
  }
}
const HELLO = 'data: {"model":"m","choices":[{"index":0,"delta":{"content":"Hello"},"finish_reason":"stop"}]}';
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
/** A provider that takes the request and says nothing. */
const silence = (init) => new Promise((_, reject) => init.signal.addEventListener("abort", () => reject(init.signal.reason), { once: true }));
const ask = (client, signal) => client.chat({ model: "m", messages: [{ role: "user", content: "hi" }], signal });

test("a request whose reply has not begun is sent once more, and that one may take its time", async () => {
  const updates = [];
  const client = new LlmClient({ baseUrl: "https://example.test", apiKey: "k", trace: { start: () => "s", update: (_s, u) => updates.push(u), end() {}, fail() {} } });
  client.replyStartMs = 30;
  const late = async () => {
    await wait(90);
    return sse([HELLO, "data: [DONE]"]);
  };
  await withReplies([silence, late], async (sent) => {
    assert.equal((await ask(client)).content, "Hello");
    assert.equal(sent.length, 2);
    assert.deepEqual(updates.filter((u) => u.askedAgain), [{ askedAgain: true }]);
  });
  // Silent both times: it ends when the message does, with that reason.
  const message = new AbortController();
  setTimeout(() => message.abort(new DOMException("90 seconds are up", "TimeoutError")), 90);
  await withReplies([silence], async (sent) => {
    await assert.rejects(ask(client, message.signal), /90 seconds are up/);
    assert.equal(sent.length, 2);
  });
});

test("a reply that has begun is not cut off for being slow", async () => {
  const client = new LlmClient({ baseUrl: "https://example.test", apiKey: "k" });
  client.replyStartMs = 30;
  const slow = async () => {
    const bytes = new TextEncoder();
    const stream = new ReadableStream({
      async start(c) {
        c.enqueue(bytes.encode(`${START}\n\n`));
        await wait(90);
        c.enqueue(bytes.encode(`${HELLO}\n\ndata: [DONE]\n\n`));
        c.close();
      },
    });
    return new Response(stream, { status: 200, headers: { "Content-Type": "text/event-stream" } });
  };
  await withReplies([slow], async (sent) => {
    assert.equal((await ask(client)).content, "Hello");
    assert.equal(sent.length, 1);
  });
});

test("models are asked to reason briefly only where the provider documents it", async () => {
  const google = "https://generativelanguage.googleapis.com/v1beta/openai";
  const groq = "https://api.groq.com/openai/v1";
  for (const [url, model, low] of [
    [google, "models/gemini-3.8-flash", true],
    [google, "gemini-2.5-flash", true],
    [google, "gemini-2.0-flash", false],
    [groq, "openai/gpt-oss-120b", true],
    [groq, "qwen/qwen3.8-27b", false],
    ["https://openrouter.ai/api/v1", "google/gemini-3.8-flash", false],
  ]) {
    assert.deepEqual(effortOptions(url, model), low ? { reasoning_effort: "low" } : {}, `${url} ${model}`);
  }
  // A model that turns the option down is asked again without it.
  const client = new LlmClient({ baseUrl: google, apiKey: "k" });
  const refusal = async () => new Response('{"error":{"message":"Thinking level is not supported for this model"}}', { status: 400 });
  await withReplies([refusal, async () => sse([HELLO, "data: [DONE]"])], async (sent) => {
    const res = await client.chat({ model: "gemini-2.5-flash", messages: [{ role: "user", content: "hi" }] });
    assert.equal(res.content, "Hello");
    assert.deepEqual(sent.map((b) => b.reasoning_effort), ["low", undefined]);
  });
});

test("once the page can answer, the agents have a limit, and a long rate-limit wait is not begun", async () => {
  const composition = { deadline: Date.now() + 90_000 };
  const clock = new DeadlineClock(composition);
  composition.clock = clock;
  const hooks = rateLimitWaitHooks(composition);
  assert.equal(hooks.allows(60_000), true);
  clock.expectAnswer(10_000);
  assert.equal(hooks.allows(2_000), true);
  assert.equal(hooks.allows(20_000), false);
  const provider = new FakeProvider([{ status: 429, body: "Please try again in 20s" }]);
  const client = new LlmClient({ baseUrl: "https://example.test", apiKey: "k" });
  const resp = await withFetch(provider, () => client._fetchWithRetry("https://example.test", {}, null, undefined, hooks));
  assert.equal(resp.status, 429);
  assert.equal(provider.calls, 1);
  // Lifted while a tool runs or once the answer has begun.
  clock.expectAnswer(20);
  clock.expectAnswer(null);
  await wait(40);
  assert.equal(clock.signal.aborted, false);
  clock.expectAnswer(20);
  await wait(40);
  assert.equal(clock.signal.aborted, true);
  assert.equal(clock.signal.reason.name, "TimeoutError");
  clock.end();
});
