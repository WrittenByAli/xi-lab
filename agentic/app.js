// The Selection Room page. The buttons here and the agents' actions call the same
// methods on App.page, so both follow one set of rules.
import { API_BASE } from "./config.js";

const FORMAT = "t20";
const GENDER = "male";
const PITCHES = ["auto", "balanced", "batting_friendly", "bowling_friendly", "spin_friendly", "seam_friendly"];
const $ = (id) => document.getElementById(id);

async function api(path, body) {
  const response = await fetch(API_BASE + path, body && {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) throw new Error(`The simulator answered ${response.status}`);
  return response.json();
}

const refuse = (reason) => ({ ok: false, reason });
const pct = (x) => `${Math.round(x * 100)}%`;

class SelectionRoom {
  teams = [];
  team = "";
  opponent = "";
  pitch = "auto";
  toss = null;
  squad = [];
  opponentSquad = [];
  xi = [];
  winProbability = null;
  lastSwapTest = null;
  version = 0;

  async load() {
    this.teams = (await api(`/teams?format=${FORMAT}&gender=${GENDER}&limit=30`)).map((t) => t.team);
    if (!this.teams.length) throw new Error("The simulator has no match data yet");
    for (const id of ["team", "opponent"]) {
      $(id).replaceChildren(...this.teams.map((name) => new Option(name, name)));
    }
    $("pitch").replaceChildren(...PITCHES.map((p) => new Option(p.replace("_", " "), p)));
    await this.setContext({ team: this.teams[0], opponent: this.teams[1], pitch: "auto", toss: "undecided" });
    await this.renderLog();
  }

  async setContext({ team, opponent, pitch, toss }) {
    if (!this.teams.includes(team)) return refuse(`Unknown team. Choose one of: ${this.teams.join(", ")}`);
    if (!this.teams.includes(opponent)) return refuse(`Unknown opponent. Choose one of: ${this.teams.join(", ")}`);
    if (team === opponent) return refuse("A team cannot play itself");
    if (!PITCHES.includes(pitch)) return refuse(`Pitch must be one of: ${PITCHES.join(", ")}`);
    const squadOf = async (name) =>
      (await api(`/teams/${encodeURIComponent(name)}/squad?format=${FORMAT}&gender=${GENDER}&months=18`)).players;
    const [squad, opponentSquad] = await Promise.all([squadOf(team), squadOf(opponent)]);
    if (squad.length < 11) return refuse(`${team} has fewer than 11 recent players`);
    if (opponentSquad.length < 11) return refuse(`${opponent} has fewer than 11 recent players`);
    Object.assign(this, { team, opponent, pitch, toss: toss === "undecided" ? null : toss, squad, opponentSquad });
    this.xi = [];
    this.winProbability = null;
    this.lastSwapTest = null;
    this.version += 1;
    this.render();
    return this.getState();
  }

  matchRequest() {
    return { format: FORMAT, gender: GENDER, pitch_condition: this.pitch };
  }

  async pickXI() {
    if (this.squad.length < 11) return refuse("Load a squad first");
    const version = this.version;
    const result = await api("/recommend", {
      ...this.matchRequest(),
      squad: this.squad,
      opponent_team: this.opponent,
      toss_decision: this.toss,
      max_overseas: 11,
    });
    const xi = result.xi.map((p) => this.squad.find((s) => s.player_id === p.player_id));
    const chance = await this.winChance(xi);
    if (version !== this.version) return refuse("The match settings changed while the XI was being picked");
    this.xi = xi;
    this.winProbability = chance;
    this.lastSwapTest = null;
    this.version += 1;
    this.render();
    return { ...this.getState(), warnings: result.warnings };
  }

  async winChance(xi) {
    const result = await api("/simulate", {
      ...this.matchRequest(),
      toss_decision: this.toss,
      team1: xi,
      team2: this.opponentSquad.slice(0, 11),
      n_sims: 4000,
    });
    return result.team1_win_prob + result.tie_prob / 2;
  }

  swapped(outName, inName) {
    const out = this.xi.findIndex((p) => p.name === outName);
    const incoming = this.squad.find((p) => p.name === inName);
    if (out < 0) return refuse(`${outName} is not in the XI`);
    if (!incoming) return refuse(`${inName} is not in the squad`);
    if (this.xi.includes(incoming)) return refuse(`${inName} is already in the XI`);
    const xi = [...this.xi];
    xi[out] = incoming;
    if (!xi.some((p) => p.is_keeper) && this.xi.some((p) => p.is_keeper)) {
      return refuse("That swap would leave the XI without a wicketkeeper");
    }
    return { ok: true, xi };
  }

  async testSwap(outName, inName) {
    const swap = this.swapped(outName, inName);
    if (!swap.ok) return swap;
    const r = await api("/compare", {
      ...this.matchRequest(),
      team1_a: swap.xi,
      team1_b: this.xi,
      opponent: this.opponentSquad.slice(0, 11),
      n_sims: 10000,
    });
    const unclear = r.ci_lower <= 0 && r.ci_upper >= 0;
    this.lastSwapTest = {
      out: outName,
      in: inName,
      change_in_win_chance_points: +(r.delta_wp * 100).toFixed(1),
      range_points: [+(r.ci_lower * 100).toFixed(1), +(r.ci_upper * 100).toFixed(1)],
      verdict: unclear ? "no clear difference" : r.delta_wp > 0 ? "swap looks better" : "swap looks worse",
    };
    this.render();
    return { ok: true, ...this.lastSwapTest };
  }

  async applySwap(outName, inName) {
    const swap = this.swapped(outName, inName);
    if (!swap.ok) return swap;
    const version = this.version;
    const chance = await this.winChance(swap.xi);
    if (version !== this.version) return refuse("The XI changed while the swap was being checked");
    this.xi = swap.xi;
    this.winProbability = chance;
    this.lastSwapTest = null;
    this.version += 1;
    this.render();
    return this.getState();
  }

  checkPublish(expectedVersion) {
    if (this.xi.length !== 11) return refuse("Pick an XI before publishing");
    if (expectedVersion !== this.version) return refuse("The XI changed. Read it again before publishing");
    return { ok: true };
  }

  async publish(expectedVersion) {
    const check = this.checkPublish(expectedVersion);
    if (!check.ok) return check;
    const entry = await api("/publish", {
      ...this.matchRequest(),
      team: this.team,
      opponent: this.opponent,
      toss_decision: this.toss,
      xi: this.xi.map((p) => p.name),
    });
    $("published").textContent = `Published at ${entry.published_at}. Fingerprint ${entry.sha256.slice(0, 16)}`;
    await this.renderLog();
    return { ok: true, ...entry };
  }

  getState() {
    const player = (p) => ({
      name: p.name,
      role: p.role,
      keeper: p.is_keeper,
      bat_rating: p.bat_rating,
      bowl_rating: p.bowl_rating,
      recent_matches: p.recent_matches,
    });
    return {
      version: this.version,
      format: "men's T20",
      teams: [...this.teams],
      pitch_options: [...PITCHES],
      team: this.team,
      opponent: this.opponent,
      pitch: this.pitch,
      toss: this.toss || "undecided",
      xi: this.xi.map(player),
      bench: this.squad.filter((p) => !this.xi.includes(p)).map(player),
      estimated_win_chance: this.winProbability === null ? null : pct(this.winProbability),
      last_swap_test: this.lastSwapTest,
      note: "Estimates from a simulation that is often close to a coin flip in back-tests. Not betting advice.",
    };
  }

  render() {
    $("team").value = this.team;
    $("opponent").value = this.opponent;
    $("pitch").value = this.pitch;
    $("toss").value = this.toss || "undecided";
    const row = (p) => {
      const li = document.createElement("li");
      const role = p.role.replaceAll("_", " ") + (p.is_keeper ? ", keeper" : "");
      li.append(Object.assign(document.createElement("strong"), { textContent: p.name }), ` ${role}`);
      return li;
    };
    $("xi").replaceChildren(...this.xi.map(row));
    $("xi-empty").hidden = this.xi.length > 0;
    $("chance").textContent = this.winProbability === null ? "" : `Estimated win chance: ${pct(this.winProbability)}`;
    $("publish").disabled = this.xi.length !== 11;
    const fill = (id, list) => $(id).replaceChildren(...list.map((p) => new Option(p.name, p.name)));
    fill("swap-out", this.xi);
    fill("swap-in", this.squad.filter((p) => !this.xi.includes(p)));
    $("swap").hidden = this.xi.length !== 11 || this.squad.length <= 11;
    const t = this.lastSwapTest;
    $("swap-result").textContent = t
      ? `${t.in} for ${t.out}: ${t.verdict} (${t.change_in_win_chance_points} points, range ${t.range_points.join(" to ")})`
      : "";
  }

  async renderLog() {
    const entries = await api("/publish?limit=5");
    $("log").replaceChildren(
      ...entries.map((e) => {
        const li = document.createElement("li");
        li.textContent = `${e.published_at.slice(0, 16).replace("T", " ")} UTC: ${e.team} v ${e.opponent} (${e.sha256.slice(0, 10)})`;
        return li;
      }),
    );
  }
}

export class App {
  static page = new SelectionRoom();
}

if (typeof document !== "undefined") {
  const page = App.page;
  const run = async (work) => {
    $("page-status").textContent = "Working…";
    try {
      const result = await work();
      $("page-status").textContent = result && result.ok === false ? result.reason : "";
    } catch (error) {
      $("page-status").textContent = `${error.message}. Check that the simulator API is running.`;
    }
  };
  const changeContext = () =>
    run(() =>
      page.setContext({
        team: $("team").value,
        opponent: $("opponent").value,
        pitch: $("pitch").value,
        toss: $("toss").value,
      }),
    );
  for (const id of ["team", "opponent", "pitch", "toss"]) $(id).addEventListener("change", changeContext);
  $("pick").addEventListener("click", () => run(() => page.pickXI()));
  $("test-swap").addEventListener("click", () => run(() => page.testSwap($("swap-out").value, $("swap-in").value)));
  $("apply-swap").addEventListener("click", () => run(() => page.applySwap($("swap-out").value, $("swap-in").value)));
  $("publish").addEventListener("click", () => {
    const version = page.version;
    if (window.confirm(`Publish this ${page.team} XI? It goes on a public log and cannot be removed.`)) {
      run(() => page.publish(version));
    }
  });
  run(() => page.load());
}
