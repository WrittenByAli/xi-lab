// llm.js — the LlmClient intrinsic: an OpenAI-compatible chat-completions client.
// Changed by agentic-web. See README.md in this folder for what changed.

import { assertModelForRouter, normalizeModelName } from "./model.js";
import { ProviderError } from "./provider-error.js";
import { ProviderHttpError } from "./provider-http-error.js";

function hostOf(url) {
  try { return new URL(url).host; } catch { return url || "?"; }
}

// XI-Lab edit: how long a reply may take to begin before the request is sent again. The
// site's own shared model may hold a request for 20 s, so this is longer.
export const REPLY_START_MS = 30000;

// XI-Lab edit: ask for short reasoning where the provider documents the option. The
// agents' work is choosing a tool and quoting its result. Gemini 3.8 Flash reasons at
// "medium" unless told otherwise, and with several calls in a turn a visitor's message ran
// out of its 90 seconds. Google's OpenAI-style API takes "low" for every model from Gemini
// 2.5 on (https://ai.google.dev/gemini-api/docs/openai#thinking), and Groq for gpt-oss.
export function effortOptions(baseUrl, model) {
  const host = hostOf(baseUrl);
  const name = String(model || "").replace(/^models\//, "");
  const short = host === "generativelanguage.googleapis.com" ? /^gemini-(?!1|2\.0)/.test(name)
    : host === "api.groq.com" && name.includes("gpt-oss");
  return short ? { reasoning_effort: "low" } : {};
}

// XI-Lab edit: one request's signal. It follows the message's own signal, and it also stops
// the request when its reply has not begun in time, so that chat() can send it again.
class ReplyWatch {
  constructor(outer, limitMs) {
    this.outer = outer;
    this.limitMs = limitMs;
    this.stalled = false;
    this.timer = null;
    this.controller = new AbortController();
    this.signal = this.controller.signal;
    this.follow = () => this.controller.abort(outer.reason);
    if (outer?.aborted) this.follow();
    else outer?.addEventListener("abort", this.follow, { once: true });
  }

  // The request is out: give its reply until the limit to begin.
  start() {
    this.stop();
    if (!Number.isFinite(this.limitMs)) return;
    this.timer = setTimeout(() => {
      this.stalled = true;
      this.controller.abort(new DOMException("The AI model did not begin its reply in time.", "TimeoutError"));
    }, this.limitMs);
  }

  // The reply has begun, or the provider refused the request.
  stop() {
    clearTimeout(this.timer);
  }

  end() {
    this.stop();
    this.outer?.removeEventListener("abort", this.follow);
  }
}

export function isMockResponse(configuredMock, routeKind, model) {
  return !!configuredMock || routeKind === "mock" || /neuro-san-mock/.test(model || "");
}

export function browserMockCompletion(messages = [], tools = []) {
  const called = new Set(messages.filter((m) => m?.role === "tool" && m.name).map((m) => m.name));
  const available = (tools || []).map((tool) => tool?.function).filter((fn) => fn?.name);
  const next = available.find((fn) => !called.has(fn.name));
  const lastUser = [...messages].reverse().find((m) => m?.role === "user");
  const request = typeof lastUser?.content === "string" ? lastUser.content : JSON.stringify(lastUser?.content || "");
  if (next) {
    const args = {};
    const schema = next.parameters || {};
    for (const name of schema.required || []) args[name] = request;
    for (const name of ["request", "inquiry", "search_terms", "query", "input"]) {
      if (schema.properties?.[name] || (schema.required || []).includes(name)) args[name] ??= request;
    }
    return {
      content: "",
      toolCalls: [{
        id: `call_${next.name}`,
        type: "function",
        function: { name: next.name, arguments: JSON.stringify(args) },
      }],
      finishReason: "tool_calls",
      usage: null,
      model: "neuro-san-mock-browser",
    };
  }
  const results = messages.filter((m) => m?.role === "tool").map((m) => String(m.content || ""));
  const content = results.length
    ? `(mock summary) Based on the tools I consulted: ${results.join(" ").slice(0, 1200)}`
    : "(mock) I have no grounded tool output to summarize for this request.";
  return { content, toolCalls: [], finishReason: "stop", usage: null, model: "neuro-san-mock-browser" };
}

//
// In production this is @langchain/openai's ChatOpenAI pointed at a router base
// URL. Here it is a direct fetch to any OpenAI-compatible endpoint (LiteLLM,
// OpenRouter, vLLM, Ollama, Docker Model Runner, or the demo mock router). The
// BYOK key is never put in the URL and is sent only to the chosen router as
// Authorization.

export class LlmClient {
  constructor({ baseUrl, apiKey, trace, mock, publisherFunded }) {
    this.baseUrl = (baseUrl || "").replace(/\/$/, "");
    this.trace = trace;
    this.mock = !!mock;
    // A publisher-funded router is paid for by the site. It needs no key and
    // never receives the visitor's.
    this.publisherFunded = !!publisherFunded;
    this.apiKey = this.publisherFunded ? "" : apiKey || "";
  }

  // messages: [{role, content, tool_calls?, tool_call_id?, name?}]
  // tools: [{type:'function', function:{name, description, parameters}}]
  // onContentDelta: (text) => void  — streamed natural-language tokens
  async chat({ model, messages, tools, origin, parentSpan, onContentDelta, signal, waitHooks }) {
    model = normalizeModelName(model);
    // A real (non-mock) router with no API key: refuse rather than forward the
    // placeholder "demo" to a live provider (which returns a confusing 401). This
    // happens e.g. when a shared/reloaded URL keeps the proxy router but no saved
    // BYOK profile/key is available in this browser.
    if (!this.mock && !this.publisherFunded && (!this.apiKey || this.apiKey === "demo")) {
      throw new Error(`An AI provider key is required for ${hostOf(this.baseUrl) || "the configured provider"}. Open ⚙ AI model settings, paste your key, then select Save and start. Your key stays in this browser and is sent only to the configured provider.`);
    }
    assertModelForRouter(model, this.mock, hostOf(this.baseUrl));
    const span = this.trace?.start("model_call", {
      parent: parentSpan,
      origin,
      model,
      mock: this.mock,
      routerHost: hostOf(this.baseUrl),
      endpoint: `${this.baseUrl}/chat/completions`,
      keySource: this.publisherFunded ? "none: paid for by this site" : this.apiKey ? "local BYOK (not shown)" : "none",
      toolNames: (tools || []).map((t) => t.function.name),
    });

    const body = {
      model,
      messages,
      stream: true,
    };
    if (tools && tools.length) {
      body.tools = tools;
      body.tool_choice = "auto";
    }
    Object.assign(body, effortOptions(this.baseUrl, model));

    try {
      if (this.baseUrl === "browser://mock") {
        signal?.throwIfAborted?.();
        const result = browserMockCompletion(messages, tools);
        if (result.content) {
          onContentDelta?.(result.content);
          this.trace?.update(span, { streamChunk: result.content });
        }
        this.trace?.end(span, {
          finishReason: result.finishReason,
          contentChars: result.content.length,
          toolCalls: result.toolCalls.map((t) => t.function.name),
          usage: null,
          mock: true,
          verifiedReal: false,
          respModel: result.model,
          routeKind: "browser-mock",
        });
        return result;
      }
      const headers = {
        "Content-Type": "application/json",
        ...(this.apiKey ? { Authorization: `Bearer ${this.apiKey}` } : {}),
      };
      if (hostOf(this.baseUrl) === "api.anthropic.com") {
        headers["anthropic-dangerous-direct-browser-access"] = "true";
      }
      // XI-Lab edit: a reply the provider stops mid-stream because the model wrote a tool
      // call it cannot parse (Groq's tool_use_failed, common with gpt-oss-20b) is asked
      // for again, at most twice, while no text has reached the visitor. A request whose
      // reply has not begun after REPLY_START_MS is sent again once, and that one may take
      // as long as the message has left.
      let malformed = 0;
      let limitMs = this.replyStartMs ?? REPLY_START_MS;
      for (;;) {
        const watch = new ReplyWatch(signal, limitMs);
        try {
          const resp = await this._fetchWithRetry(`${this.baseUrl}/chat/completions`, {
            method: "POST",
            headers,
            body: JSON.stringify(body),
            signal: watch.signal,
          }, span, watch.signal, waitHooks, watch);
          if (!resp.ok) {
            const txt = await resp.text().catch(() => "");
            // XI-Lab edit: an older model that refuses the reasoning option is asked
            // without it.
            if (resp.status === 400 && body.reasoning_effort && /reasoning|thinking/i.test(txt)) {
              delete body.reasoning_effort;
              continue;
            }
            // A publisher-funded router's plain-text refusal (its free allowance is used
            // up, say) is written for the visitor, so show it as it is. The trace keeps the
            // status, and an empty body falls back to the usual message.
            if (this.publisherFunded && txt.trim() && (resp.headers.get("Content-Type") || "").startsWith("text/plain")) {
              this.trace?.update(span, { httpStatus: resp.status });
              throw new Error(txt.slice(0, 300));
            }
            // The visitor gets a short message that says what to do. The trace keeps the
            // provider's reply, without the visitor's key if the provider repeats it.
            const httpError = ProviderHttpError.fromReply(resp.status, txt, this.baseUrl, this.apiKey);
            this.trace?.update(span, {
              httpStatus: resp.status,
              responseText: httpError.body,
            });
            throw httpError;
          }

          const routeKind = resp.headers.get("X-Nsdeploy-LLM-Route") || "";
          const result = await this._readSse(resp, onContentDelta, span, watch.signal, () => watch.stop());
          if (result.streamError) {
            const e = result.streamError;
            this.trace?.update(span, { streamError: String(e.code || e.type || "error") });
            if (e.code === "tool_use_failed" && !result.content) {
              const call = noArgumentCall(e.failed_generation, tools);
              if (call) {
                this.trace?.end(span, { finishReason: "tool_calls", toolCalls: [call.function.name], recoveredToolCall: true });
                return { content: "", toolCalls: [call], finishReason: "tool_calls", usage: null, model };
              }
              if (malformed < 2) {
                malformed += 1;
                continue;
              }
            }
            throw new Error(streamErrorMessage(e, hostOf(this.baseUrl)));
          }
          const respMock = isMockResponse(this.mock, routeKind, result.model);
          this.trace?.end(span, {
            finishReason: result.finishReason,
            contentChars: result.content.length,
            toolCalls: result.toolCalls.map((t) => t.function.name),
            usage: result.usage,
            mock: respMock,
            verifiedReal: !respMock && !!result.model,
            respModel: result.model,
            routeKind,
          });
          return result;
        } catch (error) {
          if (!watch.stalled || signal?.aborted) throw error;
          limitMs = Infinity;
          this.trace?.update(span, { askedAgain: true });
        } finally {
          watch.end();
        }
      }
    } catch (err) {
      const friendlyError = ProviderError.friendly(err, this.baseUrl);
      // Trace a stopped call by why its signal stopped it, whatever error the client gave:
      // steering stops it with an AbortError, the message's deadline with a TimeoutError.
      if (signal?.aborted && signal.reason?.name === "AbortError") {
        this.trace?.end(span, { status: "steered", interrupted: true });
      } else {
        this.trace?.fail(span, signal?.aborted ? signal.reason : friendlyError);
      }
      throw friendlyError;
    }
  }

  // XI-Lab edit: wait and retry when the provider says to. A free tier's per-minute
  // token limit (Groq's is 8,000 for its default model) is used up within one turn of
  // a multi-step agent, so without this a visitor's first request could fail with 429.
  // Waits as long as the provider asks (retry-after, Groq's "try again in 12.66s",
  // Google's retryDelay), and gives up on a wait that looks like a daily quota.
  // waitHooks.pause() and .resume(ms) stop the message's deadline clock while it waits:
  // the time the provider makes us wait is not the agents' time.
  // A request too large for the tier (HTTP 413) is sent once more without the chat's
  // earlier turns (dropEarlierTurns).
  // watch, when given, times how long each request's reply takes to begin (ReplyWatch).
  async _fetchWithRetry(url, init, span, signal, waitHooks, watch) {
    const MAX_RETRIES = 6;
    const MAX_TOTAL_WAIT_MS = 75000;
    const MAX_ONE_WAIT_MS = 60000;
    let waited = 0;
    let shrunk = false;
    for (let attempt = 0; ; attempt++) {
      watch?.start();
      const resp = await fetch(url, init);
      if (!resp.ok) watch?.stop();
      if (resp.status === 413 && !shrunk) {
        shrunk = true;
        const smaller = dropEarlierTurns(init?.body);
        if (smaller) {
          this.trace?.update(span, { retry: attempt + 1, httpStatus: 413, shortened: true });
          init = { ...init, body: smaller };
          continue;
        }
      }
      const retryable = resp.status === 429 || resp.status === 500 || resp.status === 502 || resp.status === 503 || resp.status === 504;
      if (resp.ok || !retryable || attempt >= MAX_RETRIES) return resp;
      const text = await resp.clone().text().catch(() => "");
      const wait = retryWaitMs(resp.headers.get("retry-after"), text, attempt);
      if (wait == null || wait > MAX_ONE_WAIT_MS || waited + wait > MAX_TOTAL_WAIT_MS) return resp;
      // The site can already answer by itself (Engine.siteAnswers): do not keep the
      // visitor waiting longer than that answer may take.
      if (waitHooks?.allows && !waitHooks.allows(wait)) return resp;
      this.trace?.update(span, { retry: attempt + 1, httpStatus: resp.status, waitMs: wait });
      waitHooks?.pause?.();
      const started = Date.now();
      try {
        await sleepUnlessAborted(wait, signal);
      } finally {
        waitHooks?.resume?.(Date.now() - started);
        // Spans merge their updates, so clear the wait before the reply streams.
        this.trace?.update(span, { waitMs: 0 });
      }
      waited += wait;
    }
  }

  // onBegin is called once, when the first bytes of the reply arrive.
  async _readSse(resp, onContentDelta, span, signal, onBegin) {
    const reader = resp.body.getReader();
    const cancel = () => reader.cancel(signal?.reason).catch(() => {});
    signal?.addEventListener("abort", cancel, { once: true });
    if (signal?.aborted) {
      await cancel();
      signal.throwIfAborted();
    }
    const dec = new TextDecoder();
    let buf = "";
    let content = "";
    const toolCalls = []; // one slot per call: its index when free, otherwise the next one
    // byIndex: each index (null for none) -> the slot its latest piece went to.
    // byId: each call id -> its slot.
    const slots = { byIndex: new Map(), byId: new Map() };
    let finishReason = null;
    let usage = null;
    let model = null;

    let streamError = null;
    const handleChunk = (json) => {
      // XI-Lab edit: an error sent inside the stream (Groq's "event: error"), which
      // otherwise read as an empty answer.
      if (json.error) {
        streamError = json.error;
        return;
      }
      if (json.model) model = json.model;
      if (json.usage) usage = json.usage;
      const choice = json.choices?.[0];
      if (!choice) return;
      const delta = choice.delta || {};
      if (delta.content) {
        content += delta.content;
        if (!signal?.aborted) {
          onContentDelta?.(delta.content);
          this.trace?.update(span, { streamChunk: delta.content });
        }
      }
      if (delta.tool_calls) {
        for (const tc of delta.tool_calls) {
          const idx = LlmClient.toolCallSlot(toolCalls, tc, slots);
          if (!toolCalls[idx]) toolCalls[idx] = { id: tc.id, type: "function", function: { name: "", arguments: "" } };
          if (tc.id) toolCalls[idx].id = tc.id;
          if (tc.function?.name) toolCalls[idx].function.name += tc.function.name;
          if (tc.function?.arguments) toolCalls[idx].function.arguments += tc.function.arguments;
          // Gemini 3 puts a thought signature here. It rejects the next request unless
          // the signature comes back on the same call, so keep the field as received.
          if (tc.extra_content) toolCalls[idx].extra_content = tc.extra_content;
        }
      }
      if (choice.finish_reason) finishReason = choice.finish_reason;
    };

    try {
      for (;;) {
        const { value, done } = await reader.read();
        signal?.throwIfAborted();
        onBegin?.();
        onBegin = null;
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let nl;
        while ((nl = buf.indexOf("\n")) >= 0) {
          const line = buf.slice(0, nl).trim();
          buf = buf.slice(nl + 1);
          if (!line || !line.startsWith("data:")) continue;
          const payload = line.slice(5).trim();
          if (payload === "[DONE]") continue;
          try {
            handleChunk(JSON.parse(payload));
          } catch {
            /* ignore malformed keep-alive lines */
          }
        }
      }
    } finally {
      signal?.removeEventListener("abort", cancel);
    }

    // A call with no arguments can arrive as ""; send it back as valid JSON.
    for (const t of toolCalls) if (t && !t.function.arguments.trim()) t.function.arguments = "{}";

    return { content, toolCalls: toolCalls.filter(Boolean), finishReason, usage, model, streamError };
  }

  /**
   * Return the slot in toolCalls that one streamed tool-call piece belongs to.
   *
   * A piece with the id of a call already started continues that call, even when pieces
   * of two calls interleave. Otherwise the piece goes to the current call at its index.
   * Most routers number each call and send its id on the first piece. Some routers
   * (LiteLLM, MLflow, older Ollama) number every call 0, so a new id starts a new call.
   * Gemini sends no index (or index null), sometimes with an empty id, so with no index a
   * second function name starts a new call too. A new call takes the slot its index names
   * when that slot is free, so calls keep the router's order even if they start out of order.
   *
   * :param toolCalls: The calls put together so far, one per slot.
   * :param piece: One entry of a chunk's delta.tool_calls.
   * :param slots: This stream's lookups, updated here. byIndex maps each index (null for
   *     pieces with no index) to the slot its latest piece went to, and byId maps each call
   *     id to its slot, so no lookup scans toolCalls.
   * :return: The slot number.
   */
  static toolCallSlot(toolCalls, piece, slots) {
    const index = Number.isInteger(piece.index) ? piece.index : null;
    let slot = piece.id ? slots.byId.get(piece.id) : undefined;
    if (slot === undefined) {
      slot = slots.byIndex.get(index);
      const call = slot === undefined ? undefined : toolCalls[slot];
      // A new id starts a new call. With no index, so does a second name: numbered pieces
      // may split a name, but a call with no index sends its name once.
      const secondName = index === null && piece.function?.name && call?.function?.name;
      if (!call || (piece.id && call.id) || secondName) {
        // A reused index, or no index, puts the new call at the end.
        slot = index !== null && !toolCalls[index] ? index : toolCalls.length;
      }
    }
    slots.byIndex.set(index, slot);
    // The caller gives the call this id, so later pieces with it find the call here.
    if (piece.id) slots.byId.set(piece.id, slot);
    return slot;
  }
}


// XI-Lab edit: how long the provider asked us to wait, in ms, or null when it gave no
// usable hint and the status is not worth a blind retry. A small margin is added, since
// the provider's window has just closed when its stated wait ends.
export function retryWaitMs(retryAfter, bodyText, attempt) {
  const margin = 500;
  if (retryAfter != null && retryAfter !== "") {
    const secs = Number(retryAfter);
    if (Number.isFinite(secs) && secs >= 0) return Math.ceil(secs * 1000) + margin;
    const at = Date.parse(retryAfter);
    if (Number.isFinite(at)) return Math.max(0, at - Date.now()) + margin;
  }
  const text = String(bodyText || "");
  const m = text.match(/(?:try again|retry) in\s+(?:(\d+)m)?\s*(\d+(?:\.\d+)?)\s*(ms|s)\b/i);
  if (m) {
    const n = Number(m[2]);
    const ms = (Number(m[1] || 0) * 60 + (m[3].toLowerCase() === "ms" ? n / 1000 : n)) * 1000;
    return Math.ceil(ms) + margin;
  }
  const g = text.match(/"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"/);
  if (g) return Math.ceil(Number(g[1]) * 1000) + margin;
  // No hint: back off 2 s, 4 s, 8 s ... up to 16 s.
  return Math.min(16000, 2000 * 2 ** attempt);
}

// XI-Lab edit: the call a model meant when the provider could not parse its arguments,
// for a tool that takes none. Only the tool's name is used, so nothing is guessed: such a
// tool's call is "{}" whatever the model wrote (gpt-oss-20b wrote whole made-up results).
export function noArgumentCall(failedGeneration, tools) {
  const name = String(failedGeneration || "").match(/"name"\s*:\s*"([^"]+)"/)?.[1];
  const tool = (tools || []).find((t) => t.function?.name === name);
  const params = tool?.function?.parameters;
  if (!tool || Object.keys(params?.properties || {}).length || params?.required?.length) return null;
  return { id: `recovered-${Date.now().toString(36)}`, type: "function", function: { name, arguments: "{}" } };
}

// XI-Lab edit: what the visitor reads when the provider stops a reply mid-stream.
export function streamErrorMessage(error, host) {
  const said = String(error?.message || "no reason given").slice(0, 200);
  if (error?.code === "tool_use_failed") {
    return `The AI model at ${host || "the provider"} wrote a tool call it could not read, three times. Try again, or choose another model in ⚙ AI model settings.`;
  }
  return `The AI provider at ${host || "the provider"} stopped its reply: ${said}`;
}

// XI-Lab edit: the request body without the chat's earlier turns: the system prompt,
// then the latest visitor message and everything after it (this turn's tool calls and
// results). Null when there is nothing earlier to drop or the body is not JSON.
export function dropEarlierTurns(body) {
  let req;
  try {
    req = JSON.parse(body);
  } catch {
    return null;
  }
  const msgs = Array.isArray(req?.messages) ? req.messages : null;
  if (!msgs) return null;
  let last = -1;
  for (let i = msgs.length - 1; i >= 0; i--) {
    if (msgs[i].role === "user") {
      last = i;
      break;
    }
  }
  const head = msgs.slice(0, last).filter((m) => m.role === "system");
  if (last < 0 || head.length === last) return null;
  return JSON.stringify({ ...req, messages: [...head, ...msgs.slice(last)] });
}

function sleepUnlessAborted(ms, signal) {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(signal.reason);
    const timer = setTimeout(() => { signal?.removeEventListener("abort", onAbort); resolve(); }, ms);
    const onAbort = () => { clearTimeout(timer); reject(signal.reason); };
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}
