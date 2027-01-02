// The selection meeting's live chat, on top of the runtime's own (runtime/ui.js).
//
// The runtime owns the conversation: it sends messages, asks for confirmations and shows
// answers. This file shows what the agents are doing while they do it, and what they found
// as something to look at and press. Every step shown is a real event from the runtime's
// trace, and every number is the page's own result, not the model's words.
import { App } from "./app.js";
import { el, fieldView, forecastCard, recordCard, swapCard } from "./cards.js";
import { Stage, animated } from "./motion.js";

const AGENTS = { selector: "Selector", challenger: "Challenger" };
/** What each tool is doing, in the visitor's words: [while it runs, once it has]. */
const STEPS = {
  website_get_selection_state: ["Reading the page", "Read the page"],
  website_choose_match: ["Setting the match", "Set the match"],
  website_pick_xi: ["Simulating XIs to pick the best eleven", "Picked the XI"],
  website_test_swap: ["Playing 10,000 matches with the swap", "Tested the swap"],
  website_apply_swap: ["Making the swap", "Made the swap"],
  website_publish_xi: ["Waiting for you to confirm", "Publishing step finished"],
  website_list_teams: ["Looking up the teams", "Looked up the teams"],
  website_get_squad: ["Loading the squad", "Loaded the squad"],
  website_compare_players: ["Putting the players side by side", "Compared the players"],
  website_forecast_match: ["Running the calibrated forecast", "Ran the forecast"],
  website_get_model_record: ["Opening the model's record", "Opened the model's record"],
  website_get_public_log: ["Reading the public log", "Read the public log"],
  website_suggest_xi: ["Simulating XIs", "Suggested an XI"],
  challenger: ["Calling the challenger", "Heard the challenger"],
  render_cruse: ["Laying out the answer", "Laid out the answer"],
};
const OPENERS = [
  "Pick India's XI against Pakistan on a spin friendly pitch, batting first.",
  "Who wins Australia v England, and is it a firm call?",
  "Pick England's XI against South Africa.",
  "How accurate are your forecasts?",
];
const seconds = (ms) => `${(ms / 1000).toFixed(1)} s`;

export class Meeting {
  static msgs = null;
  static turn = null;
  /** The page results of this turn, by action name. */
  static found = new Map();

  /**
   * Start listening. site.js calls this once the runtime has mounted the chat.
   *
   * :param engine: The runtime's engine, whose trace carries the events.
   * :param ready: False when the chat still needs the visitor's key.
   */
  static start(engine, ready) {
    Meeting.msgs = document.querySelector("#ns-msgs");
    Meeting.input = document.querySelector("#ns-input");
    if (!Meeting.msgs || !Meeting.input || !engine?.trace) return;
    Meeting.input.setAttribute("aria-label", "Message the selection meeting");
    engine.trace.addEventListener("event", (e) => {
      try {
        Meeting.on(e.detail);
      } catch (error) {
        // The live view is extra. A fault in it must not stop the answer.
        console.error("Live view", error);
      }
    });
    const before = App.page.onAction;
    App.page.onAction = (name, result) => {
      before(name, result);
      Meeting.found.set(name, result);
    };
    // The match card above the chat grows and shrinks as the agents work. Keep the chat
    // where the visitor is reading it.
    const draw = App.page.onChange;
    App.page.onChange = () => Meeting.hold(draw);
    for (const seat of document.querySelectorAll("[data-seat]")) seat.addEventListener("click", () => Meeting.inspect(seat.dataset.seat));
    new MutationObserver(Meeting.watch).observe(Meeting.msgs, { childList: true });
    document.querySelector("#ns-newchat")?.addEventListener("click", () => setTimeout(() => Meeting.suggest(OPENERS, "Try one of these")));
    Meeting.composer();
    if (ready) Meeting.suggest(OPENERS, "Try one of these");
  }

  /** Run a change to the page without moving the chat on screen. */
  static hold(change) {
    const chat = document.querySelector("#agent-app");
    const before = chat.getBoundingClientRect();
    const reading = before.top < innerHeight && before.bottom > 0;
    if (!reading) return change();
    document.documentElement.style.overflowAnchor = "none";
    change();
    const moved = chat.getBoundingClientRect().top - before.top;
    if (moved) scrollBy({ top: moved, behavior: "instant" });
    requestAnimationFrame(() => document.documentElement.style.removeProperty("overflow-anchor"));
  }

  /** Send a message as if the visitor had typed it. */
  static ask(text) {
    const send = document.querySelector("#ns-send");
    if (Meeting.turn || !send || send.disabled) return;
    Meeting.input.value = text;
    send.click();
  }

  /** The runtime's own card for an agent: its role, instructions and what it did. */
  static inspect(who) {
    const nodes = [...document.querySelectorAll("#ns-anodes .ns-anode")];
    (nodes.find((n) => n.textContent.toLowerCase().includes(who)) || nodes[0])?.click();
  }

  // ── A turn, as it happens ─────────────────────────────────────────────────────────

  static on(ev) {
    if (ev.kind === "run" && ev.phase === "start" && !Meeting.turn) return Meeting.open(ev);
    const turn = Meeting.turn;
    if (!turn) return;
    if (ev.kind === "run" && ev.phase === "end") return Meeting.close(ev);
    if (ev.kind === "agent" && AGENTS[ev.agent]) {
      if (ev.phase === "start") Meeting.speak(ev.agent);
      if (ev.phase === "end" && ev.agent === "challenger") Meeting.speak("selector");
      return;
    }
    if (ev.kind === "model_call") {
      if (ev.phase === "start") {
        turn.text = "";
        Meeting.say(turn.steps.size ? "Weighing up what came back" : "Thinking it over");
      } else if (ev.phase === "update" && ev.streamChunk && turn.who === "selector") Meeting.draft(ev.streamChunk);
      else if (ev.phase === "update" && ev.waitMs) Meeting.wait(ev.waitMs);
      else if (ev.phase === "update" && ev.askedAgain) Meeting.say("The AI model is slow. Asking it again");
      return;
    }
    if (ev.kind === "tool") {
      if (ev.phase === "start") Meeting.step(ev);
      if (ev.phase === "end") Meeting.stepDone(ev);
    }
  }

  static open(ev) {
    Meeting.clearChips();
    Meeting.found.clear();
    const card = el("details", "turn is-live");
    card.open = true;
    const line = el("summary", "turn-line");
    const ball = el("span", "turn-ball");
    ball.setAttribute("aria-hidden", "true");
    ball.append(el("i"));
    const clock = el("span", "turn-clock tnum");
    const now = el("span", "turn-now", "Thinking it over");
    line.append(ball, now, clock);
    const steps = el("ol", "turn-steps");
    const draft = el("div", "turn-draft");
    draft.hidden = true;
    draft.setAttribute("aria-hidden", "true");
    card.append(line, steps, draft);
    Meeting.msgs.append(card);
    Meeting.turn = { id: ev.id, card, now, clock, list: steps, draftBox: draft, steps: new Map(), text: "", who: "selector", at: performance.now() };
    Meeting.turn.timer = setInterval(() => {
      const t = Meeting.turn;
      if (!t) return;
      t.clock.textContent = seconds(performance.now() - t.at);
      if (t.until) {
        const left = Math.ceil((t.until - performance.now()) / 1000);
        t.now.textContent = left > 0 ? `The free model is busy. Going on in ${left} s` : "Going on";
        if (left <= 0) t.until = 0;
      }
    }, 100);
    document.querySelector("#table")?.classList.add("is-live");
    Meeting.speak("selector");
    Meeting.scroll();
  }

  static say(text) {
    Meeting.turn.until = 0;
    Meeting.turn.now.textContent = text;
  }

  static wait(ms) {
    if (ms > 1500) Meeting.turn.until = performance.now() + ms;
  }

  /** The answer as the model writes it. The runtime's finished answer takes its place. */
  static draft(chunk) {
    const t = Meeting.turn;
    t.text += chunk;
    const text = t.text.trimStart();
    // Not prose: a tool call or an envelope the runtime will unpack.
    if (!text || /^[{[<`]/.test(text)) return;
    if (t.draftBox.hidden) Meeting.say("Writing the answer");
    t.draftBox.hidden = false;
    t.draftBox.textContent = text.replace(/\*\*|__|^#+ /gm, "");
    Meeting.scroll();
  }

  static speak(who) {
    const t = Meeting.turn;
    if (t) t.who = who;
    Stage.speaker(who);
    const table = document.querySelector("#table");
    if (table) table.dataset.speaker = who || "";
    for (const seat of document.querySelectorAll("[data-seat]")) {
      seat.classList.toggle("is-speaking", seat.dataset.seat === who);
      seat.querySelector(".seat-line").textContent = seat.dataset.seat === who ? (who === "challenger" ? "Making the case" : "On it") : who ? "Listening" : seat.dataset.idle;
    }
  }

  static step(ev) {
    const t = Meeting.turn;
    const [doing] = STEPS[ev.tool] || ["Using a tool"];
    Meeting.say(doing);
    t.draftBox.hidden = true;
    const li = el("li", `turn-step is-running by-${t.who}`);
    li.append(el("span", "turn-tick"), el("span", "turn-what", doing), el("span", "turn-took tnum"));
    t.steps.set(ev.id, li);
    t.list.append(li);
    const line = document.querySelector(`[data-seat="${t.who}"] .seat-line`);
    if (line) line.textContent = doing;
    Meeting.scroll();
  }

  static stepDone(ev) {
    const li = Meeting.turn.steps.get(ev.id);
    if (!li) return;
    const failed = ev.status === "error" || /"status":"(?:cancelled|unknown)"|"ok":false/.test(ev.resultPreview || "");
    li.classList.replace("is-running", failed ? "is-off" : "is-done");
    const [doing, did] = STEPS[ev.tool] || ["", "Used a tool"];
    li.querySelector(".turn-what").textContent = failed ? `${doing || "Using a tool"}: not done` : did;
    li.querySelector(".turn-took").textContent = ev.durationMs == null ? "" : seconds(ev.durationMs);
  }

  static close(ev) {
    const t = Meeting.turn;
    clearInterval(t.timer);
    Meeting.turn = null;
    const n = t.steps.size;
    t.draftBox.remove();
    t.card.classList.remove("is-live");
    t.now.textContent = ev.status === "error" ? "Stopped" : n ? `${n} step${n === 1 ? "" : "s"}` : "Answered";
    t.clock.textContent = seconds(performance.now() - t.at);
    t.card.open = false;
    if (!n) t.card.classList.add("is-bare");
    document.querySelector("#table")?.classList.remove("is-live");
    Meeting.speak(null);
    // The runtime adds the answer right after this event; the results go under it.
    setTimeout(() => {
      if (Meeting.turn) return;
      Meeting.results(ev.status !== "error");
      Meeting.scroll();
    }, 60);
  }

  // ── What came back ────────────────────────────────────────────────────────────────

  static results(ok) {
    const page = App.page;
    const got = (name) => {
      const r = Meeting.found.get(name);
      return r && r.ok !== false ? r : null;
    };
    const state = page.getState();
    const show = (card) => {
      card.classList.add("chat-card");
      Meeting.msgs.append(card);
    };
    if (got("pick_xi") || got("apply_swap")) {
      show(Meeting.xiCard(state));
      return Meeting.suggest(["Who is the unluckiest player to miss out? Test the swap.", "How accurate is this forecast?", "Publish this XI."], "Next");
    }
    if (got("test_swap") && state.last_swap_test) return show(Meeting.swap(state.last_swap_test));
    const forecast = got("forecast_match");
    if (forecast?.win_chance) {
      show(forecastCard(forecast));
      return Meeting.suggest([`Pick ${forecast.team}'s XI against ${forecast.opponent}.`, `Pick ${forecast.opponent}'s XI against ${forecast.team}.`, "How accurate are your forecasts?"], "Next");
    }
    const record = got("get_model_record");
    if (record?.firm_call_accuracy) {
      show(recordCard(record));
      return Meeting.suggest(OPENERS.slice(0, 3), "Next");
    }
    if (got("publish_xi")) return Meeting.suggest([`Pick ${state.opponent}'s XI against ${state.team}.`, "Show the latest published XIs."], "Next");
    if (state.xi.length === 11) return Meeting.suggest(["Who is the unluckiest player to miss out? Test the swap.", "Publish this XI."], "Next");
    if (ok) Meeting.suggest(OPENERS.slice(0, 3), "Next");
  }

  static xiCard(state) {
    const card = el("div", "rcard rcard-xi");
    const head = el("div", "rcard-head");
    const link = el("a", "small", "See the full card");
    link.href = "#room";
    head.append(el("span", "eyebrow", `${state.team} v ${state.opponent}`), link);
    const pickOut = (name) => Meeting.ask(`Who on the bench could replace ${name}? Test that swap.`);
    card.append(head, fieldView(state.xi, pickOut, `${state.team}'s XI`), el("p", "small", "Tap a player to have the meeting test replacing them. Places on the field are illustrative."));
    if (state.forecast) card.append(forecastCard(state.forecast));
    return card;
  }

  static swap(t) {
    const card = swapCard(t);
    const row = el("div", "rcard-actions");
    const make = el("button", "btn btn-primary btn-quiet", "Make the swap");
    const keep = el("button", "btn btn-quiet", "Keep the XI");
    make.type = keep.type = "button";
    make.addEventListener("click", async () => {
      make.disabled = keep.disabled = true;
      const result = await App.page.applySwap(t.out, t.in);
      row.replaceChildren(el("p", "small", result.ok ? `Done: ${t.in} is in for ${t.out}. ${result.team} are now at ${result.forecast.win_chance}.` : result.reason));
      if (result.ok) Meeting.suggest(["Who else is unlucky to miss out? Test the swap.", "Publish this XI."], "Next");
    });
    keep.addEventListener("click", () => {
      row.replaceChildren(el("p", "small", `${t.out} keeps the place.`));
      Meeting.suggest(["Test a different bench player.", "Publish this XI."], "Next");
    });
    row.append(make, keep);
    card.append(row);
    return card;
  }

  // ── Suggestions, the message box and the bubbles ──────────────────────────────────

  static clearChips() {
    Meeting.msgs.querySelectorAll(".asks").forEach((n) => n.remove());
  }

  static suggest(list, label) {
    Meeting.clearChips();
    const box = el("div", "asks");
    box.setAttribute("role", "group");
    box.setAttribute("aria-label", label);
    list.forEach((text, i) => {
      const b = el("button", "chip", text);
      b.type = "button";
      b.style.setProperty("--i", String(i));
      b.addEventListener("click", () => Meeting.ask(text));
      box.append(b);
    });
    Meeting.msgs.append(box);
    Meeting.scroll();
  }

  /** While the box is empty and idle, its hint walks through things to ask. */
  static composer() {
    if (!animated) return;
    let i = 0;
    const idle = Meeting.input.placeholder;
    setInterval(() => {
      if (Meeting.turn || document.hidden || Meeting.input.value) return;
      Meeting.input.placeholder = i % 2 ? idle : OPENERS[(i / 2) % OPENERS.length];
      i += 1;
    }, 3800);
  }

  static watch(records) {
    for (const r of records) {
      for (const node of r.addedNodes) {
        if (node.classList?.contains("bot") && !node.classList.contains("ns-turn-status") && !node.classList.contains("ns-consent")) requestAnimationFrame(() => Meeting.unfold(node));
      }
    }
  }

  /** Bring an answer in word by word. The words are all there at once for a reader. */
  static unfold(bubble) {
    if (!animated || !bubble.isConnected) return;
    const walker = document.createTreeWalker(bubble, NodeFilter.SHOW_TEXT);
    const texts = [];
    while (walker.nextNode()) texts.push(walker.currentNode);
    let i = 0;
    for (const node of texts) {
      if (!node.data.trim() || i > 260) continue;
      const parts = document.createDocumentFragment();
      for (const piece of node.data.split(/(\s+)/)) {
        if (!piece.trim()) {
          parts.append(piece);
          continue;
        }
        const s = el("span", "w", piece);
        s.style.setProperty("--i", String(Math.min(i++, 90)));
        parts.append(s);
      }
      node.replaceWith(parts);
    }
  }

  static scroll() {
    requestAnimationFrame(() => Meeting.msgs.scrollTo({ top: Meeting.msgs.scrollHeight, behavior: animated ? "smooth" : "auto" }));
  }
}
