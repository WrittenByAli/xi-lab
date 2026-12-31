// The Selection Room page. The page's own buttons and the agents' actions call the same
// methods on App.page, so both follow one set of rules. The API calls live in xi-api.js,
// which the action bridge for other agent sites uses too.
import {
  ApiError,
  FORMAT,
  GENDER,
  PITCHES,
  SQUAD_MONTHS,
  TOSSES,
  api,
  checkConditions,
  compareXIs,
  listTeams,
  loadSquad,
  orderXI,

  playerView,
  predict,
  recommend,
  refuse,
  resolveMatch,
} from "./xi-api.js";
import { fieldView, roleClass } from "./cards.js";

const $ = (id) => document.getElementById(id);
const PITCH_LABELS = {
  auto: "Auto (from the data)",
  balanced: "Balanced",
  batting_friendly: "Batting friendly",
  bowling_friendly: "Bowling friendly",
  spin_friendly: "Spin friendly",
  seam_friendly: "Seam friendly",
};
const ROLE_LABELS = {
  pure_bat: "Batter",
  keeper_bat: "Keeper-batter",
  bat_allrounder: "Batting all-rounder",
  bowl_allrounder: "Bowling all-rounder",
  pure_bowl: "Bowler",
};
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches || navigator.webdriver;

/** Count a percentage up or down to its new value. Straight there when motion is off. */
function roll(node, text) {
  const to = parseFloat(text);
  const from = parseFloat(node.textContent);
  cancelAnimationFrame(node.rolling);
  if (calm() || !Number.isFinite(to) || to === from) {
    node.textContent = text;
    return;
  }
  const start = performance.now();
  const begin = Number.isFinite(from) ? from : 50;
  const step = (now) => {
    const t = Math.min(1, (now - start) / 900);
    if (t === 1) {
      node.textContent = text;
      return;
    }
    node.textContent = `${(begin + (to - begin) * (1 - (1 - t) ** 3)).toFixed(1)}%`;
    node.rolling = requestAnimationFrame(step);
  };
  node.rolling = requestAnimationFrame(step);
}

/** What a failed API call means for an operation that changed nothing yet. */
function refusalFrom(error, what) {
  if (error instanceof ApiError) {
    return refuse(error.stopped && error.message === "Stopped" ? `Stopped. ${what} did not change.` : `${error.message}. ${what} did not change.`);
  }
  throw error;
}

class SelectionRoom {
  teams = [];
  team = "";
  opponent = "";
  pitch = "auto";
  toss = "undecided";
  squad = [];
  opponentSquad = [];
  xi = [];
  overs = null;
  forecast = null;
  lastSwapTest = null;
  lastPublished = null;
  version = 0;
  /** The long task now running, such as "picking the XI", or null. */
  job = null;
  controller = null;
  /** Called after every change, so the page can show it. Node tests leave it empty. */
  onChange = () => {};
  /** Called after an XI is published, by the button or by an agent, so the page can reload the public log. */
  onPublished = () => {};
  /** Called with an action's name and result after an agent runs it, so the chat can draw it. */
  onAction = () => {};

  async load() {
    const teams = await listTeams();
    this.teams = teams.map((t) => t.team);
    if (this.teams.length < 2) throw new ApiError("The XI-Lab API has no men's T20 match data yet");
    const first = this.teams.includes("India") ? "India" : this.teams[0];
    const second = this.teams.includes("Pakistan") && first !== "Pakistan" ? "Pakistan" : this.teams.find((t) => t !== first);
    const result = await this.setContext({ team: first, opponent: second, pitch: "auto", toss: "undecided" });
    if (result.ok === false) throw new ApiError(result.reason);
    return result;
  }

  /** Start a long task, or refuse when one is running. */
  begin(job) {
    if (this.job) return refuse(`Wait: the page is still ${this.job}. Try again when it finishes, or press Stop.`);
    this.job = job;
    this.controller = new AbortController();
    this.onChange();
    return null;
  }

  end() {
    this.job = null;
    this.controller = null;
    this.onChange();
  }

  /** Stop the running task, if any. Nothing it would have changed changes. */
  stop() {
    if (!this.controller) return refuse("Nothing is running");
    this.controller.abort();
    return { ok: true, stopped: this.job };
  }

  /**
   * Set the match. A pick or swap started while this is loading waits for it, so it
   * works on the new match instead of being refused when the squads arrive.
   */
  setContext(context) {
    const pending = this.loadContext(context);
    this.contextLoading = pending;
    const clear = () => {
      if (this.contextLoading === pending) this.contextLoading = null;
    };
    pending.then(clear, clear);
    return pending;
  }

  /** Wait for a match change still loading, if any. */
  async settled() {
    while (this.contextLoading) await this.contextLoading.catch(() => {});
  }

  async loadContext({ team, opponent, pitch, toss }) {
    const bad = checkConditions(pitch, toss);
    if (bad) return bad;
    let match;
    try {
      match = await resolveMatch(team, opponent);
    } catch (error) {
      return refusalFrom(error, "The match");
    }
    if (!match.ok) return match;
    // Changing the match stops a pick in progress: its XI would be for the old match.
    if (this.controller) this.controller.abort();
    const version = ++this.version;
    let squad, opponentSquad;
    try {
      [squad, opponentSquad] = await Promise.all([loadSquad(match.team), loadSquad(match.opponent)]);
    } catch (error) {
      this.onChange();
      return refusalFrom(error, "The match");
    }
    if (version !== this.version) return refuse("The match was changed again while the squads were loading");
    if (squad.length < 11) return refuse(`${match.team} has fewer than 11 players in its line-ups from the last ${SQUAD_MONTHS} months`);
    if (opponentSquad.length < 11) return refuse(`${match.opponent} has fewer than 11 players in its line-ups from the last ${SQUAD_MONTHS} months`);
    Object.assign(this, { team: match.team, opponent: match.opponent, pitch, toss, squad, opponentSquad });
    this.xi = [];
    this.overs = null;
    this.forecast = null;
    this.lastSwapTest = null;
    this.version += 1;
    this.onChange();
    return { ok: true, ...this.getState() };
  }

  opponentXI() {
    return this.opponentSquad.slice(0, 11);
  }

  /**
   * Set the match where the request names one, then pick its XI. One step for the agents:
   * each extra step is another model call, which the visitor waits for.
   *
   * :param request: Any of team, opponent, pitch and toss. For a new pair of teams, a
   *   pitch or toss left out means auto and undecided; for the same pair it means no change.
   * :param options: As for pickXI().
   */
  async pickFor(request = {}, options = {}) {
    await this.settled();
    const { team, opponent, pitch, toss } = request;
    const same = (name, current) => !name || name.trim().toLowerCase() === current.toLowerCase();
    const sameMatch = same(team, this.team) && same(opponent, this.opponent);
    const context = {
      team: team || this.team,
      opponent: opponent || this.opponent,
      pitch: pitch || (sameMatch ? this.pitch : "auto"),
      toss: toss || (sameMatch ? this.toss : "undecided"),
    };
    if (!sameMatch || context.pitch !== this.pitch || context.toss !== this.toss) {
      const set = await this.setContext(context);
      if (set.ok === false) return set;
    }
    return this.pickXI(options);
  }

  /**
   * Pick the XI for the page's match.
   *
   * :param options: {signal}, an outside AbortSignal, such as the action's timeout, that
   *   stops the pick as the page's Stop button does.
   */
  async pickXI({ signal: outside } = {}) {
    await this.settled();
    if (this.squad.length < 11) return refuse("Choose two teams first");
    const busy = this.begin("picking the XI");
    if (busy) return busy;
    const version = this.version;
    const { signal } = this.controller;
    const controller = this.controller;
    if (outside) outside.addEventListener("abort", () => controller.abort(), { once: true });
    try {
      const result = await recommend(this.team, this.squad, this.opponent, this.pitch, this.toss, { signal });
      const xi = orderXI(result, this.squad);
      if (xi.length !== 11) return refuse("The optimiser did not return a full XI. Nothing changed.");
      const forecast = await predict(xi, this.opponentXI(), this.team, this.opponent, this.toss, { signal });
      if (version !== this.version) return refuse("The match settings changed while the XI was being picked. Nothing changed.");
      this.xi = xi;
      this.overs = result.bowling_plan || {};
      this.forecast = forecast;
      this.lastSwapTest = null;
      this.version += 1;
      return { ok: true, ...this.getState(), warnings: result.warnings || [] };
    } catch (error) {
      return refusalFrom(error, "The XI");
    } finally {
      this.end();
    }
  }

  swapped(outName, inName) {
    if (this.xi.length !== 11) return refuse("Pick an XI first");
    const out = this.xi.findIndex((p) => p.name === outName);
    const incoming = this.squad.find((p) => p.name === inName);
    if (out < 0) return refuse(`${outName} is not in the XI. Use a name from xi in website_get_selection_state.`);
    if (!incoming) return refuse(`${inName} is not in the ${this.team} squad. Use a name from bench in website_get_selection_state.`);
    if (this.xi.includes(incoming)) return refuse(`${inName} is already in the XI`);
    const xi = [...this.xi];
    xi[out] = incoming;
    if (!xi.some((p) => p.is_keeper) && this.xi.some((p) => p.is_keeper)) {
      return refuse("That swap would leave the XI without a wicketkeeper");
    }
    return { ok: true, xi };
  }

  async testSwap(outName, inName) {
    await this.settled();
    const swap = this.swapped(outName, inName);
    if (!swap.ok) return swap;
    const busy = this.begin("testing a swap");
    if (busy) return busy;
    const version = this.version;
    try {
      const result = await compareXIs(swap.xi, this.xi, this.opponentXI(), this.team, this.opponent, this.pitch, this.toss, {
        signal: this.controller.signal,
      });
      if (version !== this.version) return refuse("The XI changed while the swap was being tested");
      this.lastSwapTest = { out: outName, in: inName, ...result };
      this.onChange();
      return { ok: true, ...this.lastSwapTest };
    } catch (error) {
      return refusalFrom(error, "The XI");
    } finally {
      this.end();
    }
  }

  async applySwap(outName, inName) {
    await this.settled();
    const swap = this.swapped(outName, inName);
    if (!swap.ok) return swap;
    const busy = this.begin("making a swap");
    if (busy) return busy;
    const version = this.version;
    try {
      const forecast = await predict(swap.xi, this.opponentXI(), this.team, this.opponent, this.toss, { signal: this.controller.signal });
      if (version !== this.version) return refuse("The XI changed while the swap was being made. Nothing changed.");
      this.xi = swap.xi;
      // The optimiser's bowling plan was for the old XI.
      this.overs = null;
      this.forecast = forecast;
      this.lastSwapTest = null;
      this.version += 1;
      return { ok: true, ...this.getState() };
    } catch (error) {
      return refusalFrom(error, "The XI");
    } finally {
      this.end();
    }
  }

  /** The read-only check publish() runs first. site.js runs it before its dialog opens. */
  checkPublish(expectedVersion) {
    if (this.job) return refuse(`Wait: the page is still ${this.job}`);
    if (this.xi.length !== 11) return refuse("Pick an XI before publishing");
    if (expectedVersion !== this.version) {
      return refuse(`The XI changed since it was read (version ${expectedVersion}, now ${this.version}). Read it again before publishing`);
    }
    return { ok: true, match: `${this.team} v ${this.opponent}`, xi: this.xi.map((p) => p.name) };
  }

  /** The body /publish stores. */
  publishBody() {
    return {
      format: FORMAT,
      gender: GENDER,
      pitch_condition: this.pitch,
      team: this.team,
      opponent: this.opponent,
      toss_decision: this.toss === "undecided" ? null : this.toss,
      xi: this.xi.map((p) => p.name),
    };
  }

  async publish(expectedVersion) {
    const check = this.checkPublish(expectedVersion);
    if (!check.ok) return check;
    let entry;
    try {
      entry = await api("/publish", this.publishBody());
    } catch (error) {
      // An answer such as 400, 422 or 429 means the log refused it, so nothing was stored.
      // With no answer it may have been stored: the runtime reports that as unknown.
      if (error instanceof ApiError && error.status >= 400 && error.status < 500) {
        return refuse(`${error.message}. The XI was not published.`);
      }
      throw error;
    }
    this.lastPublished = { published_at: entry.published_at, fingerprint: entry.sha256, match: `${entry.team} v ${entry.opponent}` };
    this.onChange();
    this.onPublished();
    return { ok: true, ...this.lastPublished, xi: entry.xi };
  }

  getState() {
    const xi = this.xi.map((p, i) => ({
      batting_position: i + 1,
      ...playerView(p),
      overs: this.overs ? this.overs[p.player_id] || 0 : null,
    }));
    return {
      version: this.version,
      format: "men's T20",
      team: this.team,
      opponent: this.opponent,
      pitch: this.pitch,
      toss: this.toss,
      pitch_options: [...PITCHES],
      toss_options: [...TOSSES],
      busy: this.job,
      xi,
      bowling_plan: this.xi.length ? (this.overs ? "from the optimiser" : "unknown after a manual swap") : null,
      bench: this.squad.filter((p) => !this.xi.includes(p)).map(playerView),
      forecast: this.forecast,
      opponent_basis: this.team ? `${this.opponent}'s 11 most-capped players in the last ${SQUAD_MONTHS} months.` : null,
      last_swap_test: this.lastSwapTest,
      last_published: this.lastPublished,
      note: "Win chances are estimates from a calibrated model. Not betting advice. Team names: website_list_teams.",
    };
  }
}

export class App {
  static page = new SelectionRoom();
}

// ---------------------------------------------------------------------------------------
// The page's own controls. Everything below runs only in a browser.

class PageView {
  static page = App.page;

  static start() {
    const page = PageView.page;
    page.onChange = () => PageView.render();
    page.onPublished = () => {
      PageView.renderLog();
      document.dispatchEvent(new CustomEvent("xi:published"));
    };
    $("pitch").replaceChildren(...PITCHES.map((p) => new Option(PITCH_LABELS[p], p)));
    for (const id of ["team", "opponent", "pitch", "toss"]) $(id).addEventListener("change", PageView.changeContext);
    $("pick").addEventListener("click", () => PageView.run(() => page.pickXI(), "Picking the XI. The optimiser simulates candidate XIs, so this can take a minute."));
    $("stop").addEventListener("click", () => page.stop());
    $("test-swap").addEventListener("click", () =>
      PageView.run(() => page.testSwap($("swap-out").value, $("swap-in").value), "Testing the swap over 10,000 simulated matches…"),
    );
    $("apply-swap").addEventListener("click", () => PageView.run(() => page.applySwap($("swap-out").value, $("swap-in").value), "Making the swap…"));
    $("publish").addEventListener("click", PageView.publish);
    $("retry").addEventListener("click", PageView.boot);
    $("log-refresh").addEventListener("click", PageView.renderLog);
    PageView.showNetworkUrl();
    PageView.boot();
  }

  /** The URL other agent sites put in their tools: this folder, then the network name. */
  static showNetworkUrl() {
    const url = new URL("selection_room", new URL("./", import.meta.url)).href;
    $("network-url").textContent = url;
    $("copy-url").addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(url);
        $("copy-url").textContent = "Copied";
      } catch {
        getSelection().selectAllChildren($("network-url"));
        $("copy-url").textContent = "Selected";
      }
      setTimeout(() => ($("copy-url").textContent = "Copy"), 2000);
    });
  }

  static async boot() {
    $("offline").hidden = true;
    await PageView.run(async () => {
      try {
        const result = await PageView.page.load();
        const teams = [...PageView.page.teams].sort((a, b) => a.localeCompare(b));
        for (const id of ["team", "opponent"]) $(id).replaceChildren(...teams.map((name) => new Option(name, name)));
        $("team-count").textContent = `${teams.length} men's T20 teams with matches in the last 12 months.`;
        PageView.render();
        return result;
      } catch (error) {
        $("offline").hidden = false;
        $("offline-reason").textContent = error.message;
        throw error;
      }
    }, "Loading teams and squads…");
    PageView.renderLog();
  }

  static changeContext() {
    PageView.run(
      () =>
        PageView.page.setContext({
          team: $("team").value,
          opponent: $("opponent").value,
          pitch: $("pitch").value,
          toss: $("toss").value,
        }),
      "Loading squads…",
    );
  }

  /** Run one of the page's operations and report the outcome in the status line. */
  static async run(work, message) {
    const status = $("page-status");
    status.dataset.tone = "busy";
    status.textContent = message;
    try {
      const result = await work();
      if (result && result.ok === false) {
        status.dataset.tone = "warn";
        status.textContent = result.reason;
      } else {
        status.dataset.tone = "";
        status.textContent = "";
      }
      return result;
    } catch (error) {
      status.dataset.tone = "warn";
      status.textContent = `${error.message}.`;
      return null;
    } finally {
      PageView.render();
    }
  }

  static async publish() {
    const page = PageView.page;
    const version = page.version;
    const check = page.checkPublish(version);
    if (!check.ok) {
      $("page-status").dataset.tone = "warn";
      $("page-status").textContent = check.reason;
      return;
    }
    const dialog = $("publish-dialog");
    $("publish-match").textContent = check.match;
    $("publish-xi").replaceChildren(...check.xi.map((name) => Object.assign(document.createElement("li"), { textContent: name })));
    dialog.returnValue = "";
    dialog.showModal();
    $("publish-dialog-title").focus();
    const choice = await new Promise((resolve) => dialog.addEventListener("close", () => resolve(dialog.returnValue), { once: true }));
    $("publish").focus();
    if (choice !== "confirm") return;
    // page.publish() reloads the public log through onPublished.
    await PageView.run(() => page.publish(version), "Publishing…");
  }

  static render() {
    const page = PageView.page;
    const state = page.getState();
    const busy = !!page.job;
    document.body.classList.toggle("is-busy", busy);
    for (const [id, value] of [["team", page.team], ["opponent", page.opponent], ["pitch", page.pitch], ["toss", page.toss]]) {
      if (value && $(id).value !== value) $(id).value = value;
    }
    $("pick").disabled = busy || page.squad.length < 11;
    // Always shown, and enabled only while a task runs, so it never appears as a new
    // panel that looks like a question.
    $("stop").disabled = !busy;
    $("progress").hidden = !busy;
    $("match-title").textContent = page.team ? `${page.team} v ${page.opponent}` : "Choose a match";
    $("match-meta").textContent = page.team
      ? `${PITCH_LABELS[page.pitch]} pitch · ${page.toss === "undecided" ? "toss undecided" : page.toss === "bat" ? `${page.team} bat first` : `${page.team} bowl first`} · squad of ${page.squad.length}`
      : "";

    // The rows are rebuilt on every render; they animate in only when the XI changes.
    const xiList = $("xi");
    const xiKey = state.xi.map((p) => p.name).join("|");
    xiList.classList.toggle("is-new", xiList.dataset.key !== xiKey && state.xi.length > 0);
    if (xiList.dataset.key !== xiKey) {
      const field = $("field");
      field.hidden = state.xi.length === 0;
      field.replaceChildren(...(state.xi.length ? [fieldView(state.xi, PageView.chooseOut, "The XI on the field")] : []));
    }
    xiList.dataset.key = xiKey;
    xiList.replaceChildren(...state.xi.map(PageView.playerRow));
    $("xi-empty").hidden = state.xi.length > 0;
    $("xi-legend").hidden = state.xi.length === 0;
    PageView.renderForecast(state.forecast);
    $("publish").disabled = busy || state.xi.length !== 11;

    const fill = (id, list) => {
      const keep = $(id).value;
      $(id).replaceChildren(...list.map((p) => new Option(p.name, p.name)));
      if (list.some((p) => p.name === keep)) $(id).value = keep;
    };
    fill("swap-out", page.xi);
    fill("swap-in", page.squad.filter((p) => !page.xi.includes(p)));
    const canSwap = page.xi.length === 11 && page.squad.length > 11;
    $("swap").hidden = !canSwap;
    $("swap-empty").hidden = canSwap;
    for (const id of ["test-swap", "apply-swap"]) $(id).disabled = busy;
    PageView.renderSwap(state.last_swap_test);

    const pub = state.last_published;
    $("published").textContent = pub ? `Published ${pub.match} at ${pub.published_at.replace("T", " ").replace("+00:00", " UTC")}. Fingerprint ${pub.fingerprint.slice(0, 16)}…` : "";
  }

  /** A player pressed on the field: put them up for a swap, and go to the swap card. */
  static chooseOut(name) {
    $("swap-out").value = name;
    for (const b of document.querySelectorAll("#field .token")) b.classList.toggle("is-chosen", b.title === name);
    const card = $("swap").closest(".card");
    card.scrollIntoView({ block: "nearest", behavior: calm() ? "auto" : "smooth" });
    card.classList.remove("is-called");
    requestAnimationFrame(() => card.classList.add("is-called"));
    $("swap-in").focus({ preventScroll: true });
  }

  static playerRow(p) {
    const li = document.createElement("li");
    li.className = "player";
    li.style.setProperty("--i", String(p.batting_position));
    const num = Object.assign(document.createElement("span"), { className: "player-num", textContent: String(p.batting_position) });
    const main = document.createElement("span");
    main.className = "player-main";
    const name = Object.assign(document.createElement("span"), { className: "player-name", textContent: p.name });
    const role = Object.assign(document.createElement("span"), {
      className: `badge role-${roleClass(p.role)}`,
      textContent: ROLE_LABELS[p.role] || p.role.replaceAll("_", " "),
    });
    main.append(name, role);
    if (!p.rated) main.append(Object.assign(document.createElement("span"), { className: "badge caution", textContent: "unrated" }));
    const stats = document.createElement("span");
    stats.className = "player-stats tnum";
    stats.textContent = `bat ${p.bat_rating} · bowl ${p.bowl_cost}${p.overs ? ` · ${p.overs} ov` : ""}`;
    li.append(num, main, stats);
    return li;
  }

  static renderForecast(f) {
    const box = $("forecast");
    box.hidden = !f;
    if (!f) return;
    $("forecast-team").textContent = f.team;
    $("forecast-opponent").textContent = f.opponent;
    roll($("forecast-chance"), f.win_chance);
    roll($("forecast-opp-chance"), f.opponent_win_chance);
    const bar = $("forecast-bar");
    bar.style.setProperty("--share", `${Math.round(f.team_win_prob * 1000) / 10}%`);
    bar.setAttribute("aria-valuenow", String(Math.round(f.team_win_prob * 100)));
    bar.setAttribute("aria-valuetext", `${f.team} ${f.win_chance}, ${f.opponent} ${f.opponent_win_chance}`);
    const call = $("forecast-call");
    call.textContent = f.firm_call ? `Firm call: ${f.firm_call}` : "Too close to call";
    call.className = `badge ${f.firm_call ? "firm" : "neutral"}`;
    $("forecast-record").textContent = `${f.firm_call_record} Calculated ${f.moment}, with data to ${f.data_through}.`;
  }

  static renderSwap(t) {
    const box = $("swap-result");
    if (!t) {
      box.replaceChildren();
      return;
    }
    const tone = t.verdict === "swap looks better" ? "firm" : t.verdict === "swap looks worse" ? "against" : "neutral";
    const head = document.createElement("p");
    head.append(Object.assign(document.createElement("strong"), { textContent: `${t.in} for ${t.out}` }), " ");
    head.append(Object.assign(document.createElement("span"), { className: `badge ${tone}`, textContent: t.verdict }));
    const detail = Object.assign(document.createElement("p"), {
      className: "small tnum",
      textContent:
        `Simulator: ${t.simulated_change_points > 0 ? "+" : ""}${t.simulated_change_points} points (95% range ${t.simulated_range_points.join(" to ")}) over ${t.simulations.toLocaleString("en")} paired matches.` +
        (t.model_change_points == null ? "" : ` Calibrated model: ${t.model_change_points > 0 ? "+" : ""}${t.model_change_points} points, to ${t.model_win_chance_after}.`),
    });
    box.replaceChildren(head, detail);
  }

  static async renderLog() {
    const body = $("log");
    try {
      const entries = await api("/publish?limit=8");
      $("log-empty").hidden = entries.length > 0;
      body.replaceChildren(
        ...entries.map((e) => {
          const li = document.createElement("li");
          const details = document.createElement("details");
          const summary = document.createElement("summary");
          const when = Object.assign(document.createElement("time"), {
            dateTime: e.published_at,
            textContent: e.published_at.slice(0, 16).replace("T", " ") + " UTC",
          });
          summary.append(Object.assign(document.createElement("strong"), { textContent: `${e.team} v ${e.opponent}` }), " ", when);
          const xi = Object.assign(document.createElement("p"), { className: "small", textContent: (e.xi || []).join(", ") });
          const hash = Object.assign(document.createElement("p"), { className: "small mono", textContent: `sha256 ${e.sha256}` });
          details.append(summary, xi, hash);
          li.append(details);
          return li;
        }),
      );
    } catch (error) {
      $("log-empty").hidden = false;
      $("log-empty").textContent = `Could not load the public log: ${error.message}.`;
    }
  }
}

if (typeof document !== "undefined" && document.getElementById("pick")) {
  PageView.start();
}

