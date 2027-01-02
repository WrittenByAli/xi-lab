// The XI-Lab API client and the match look-ups that need no page state.
// app.js (the page), site-actions.js (the page's agent actions) and bridge/bridge-actions.js
// (the reads other agent sites may call) all use this module, so the rules are the same
// everywhere. It never touches the page, because the bridge frame has none.
import { API_BASE } from "./config.js";

export const FORMAT = "t20";
export const GENDER = "male";
export const PITCHES = ["auto", "balanced", "batting_friendly", "bowling_friendly", "spin_friendly", "seam_friendly"];
export const TOSSES = ["undecided", "bat", "bowl"];
/** Squad window in months, the same for both sides and every caller. */
export const SQUAD_MONTHS = 18;
/** The longest any API call may take before it is stopped. The optimiser takes up to a minute. */
export const TIMEOUT_MS = 120000;

/**
 * An API failure with a message a visitor can read. `status` is the HTTP status, or 0
 * when no answer came back. `stopped` is true when the Stop button or the timeout ended it.
 */
export class ApiError extends Error {
  constructor(message, { status = 0, stopped = false, detail = "" } = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.stopped = stopped;
    this.detail = detail;
  }
}

/** Turn FastAPI's error body into one sentence, without echoing the request. */
function detailOf(body) {
  if (!body || body.detail === undefined) return "";
  if (typeof body.detail === "string") return body.detail;
  if (Array.isArray(body.detail)) {
    return body.detail.map((d) => (d && d.msg) || "").filter(Boolean).slice(0, 3).join("; ");
  }
  return "";
}

/**
 * Call the API. A GET when body is undefined, else a JSON POST.
 *
 * :param path: The path after API_BASE, such as "/teams?format=t20".
 * :param body: The JSON body, or undefined for a GET.
 * :param options: {signal}, an AbortSignal that stops the call (the page's Stop button).
 * :return: The parsed JSON.
 * :raises ApiError: With a readable message. `stopped` is true when the signal or the
 *   timeout stopped it.
 */
export async function api(path, body, { signal } = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort("timeout"), TIMEOUT_MS);
  const stop = () => controller.abort("stopped");
  if (signal) {
    if (signal.aborted) stop();
    else signal.addEventListener("abort", stop, { once: true });
  }
  let response;
  try {
    response = await fetch(API_BASE + path, {
      method: body === undefined ? "GET" : "POST",
      headers: body === undefined ? { Accept: "application/json" } : { "Content-Type": "application/json", Accept: "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: controller.signal,
    });
  } catch (error) {
    if (controller.signal.aborted) {
      const timedOut = controller.signal.reason === "timeout";
      throw new ApiError(timedOut ? "The XI-Lab API took too long to answer" : "Stopped", { stopped: true });
    }
    throw new ApiError("Could not reach the XI-Lab API. Check your connection and try again");
  } finally {
    clearTimeout(timer);
    if (signal) signal.removeEventListener("abort", stop);
  }
  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }
  if (!response.ok) {
    const detail = detailOf(data);
    if (response.status === 429) {
      const wait = response.headers.get("Retry-After");
      throw new ApiError(`The XI-Lab API is busy${wait ? `. Try again in ${wait} seconds` : ". Try again in a minute"}`, { status: 429 });
    }
    throw new ApiError(detail ? `The XI-Lab API said: ${detail}` : `The XI-Lab API answered ${response.status}`, { status: response.status, detail });
  }
  if (data === null) throw new ApiError("The XI-Lab API sent an answer that is not JSON");
  return data;
}

export const refuse = (reason) => ({ ok: false, reason });

/**
 * The match look-ups only compute, so they ask the API with GET where it offers a GET
 * route that takes team names, and fall back to the older POST route with a body
 * otherwise. A GET is what HTTP and the conformance check treat as a read; the POST
 * routes exist because the body carries whole player objects. Routes found missing are
 * remembered, so each is tried once per page.
 */
const missingGetRoutes = new Set();

function query(params) {
  const q = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null) continue;
    for (const v of Array.isArray(value) ? value : [value]) q.append(key, String(v));
  }
  return q.toString();
}

async function getOrPost(getRoute, params, postRoute, body, { signal } = {}) {
  if (!missingGetRoutes.has(getRoute)) {
    try {
      return await api(`${getRoute}?${query(params)}`, undefined, { signal });
    } catch (error) {
      // FastAPI answers an unknown route with 404 "Not Found", or 405 for a POST-only one.
      const missing = error instanceof ApiError && (error.status === 405 || (error.status === 404 && error.detail === "Not Found"));
      if (!missing) throw error;
      missingGetRoutes.add(getRoute);
    }
  }
  return api(postRoute, body, { signal });
}

const tossParam = (toss) => (toss === "undecided" ? undefined : toss);
export const pct = (x) => `${Math.round(x * 1000) / 10}%`;
const round1 = (x) => Math.round(x * 1000) / 10;

/**
 * The bowling rating as people read it. The model's bowl_rating is minus the average of a
 * bowler's shrunk economy and strike rate (ml/models/ability/train.py), so every value
 * was negative and "-11.7" looked like an error. This is the average itself: lower is
 * better. The API still gets the model's value (playerIn).
 */
export function bowlCost(rating) {
  return rating === undefined || rating === null ? null : Math.round(Math.abs(rating) * 10) / 10;
}

export const RATINGS_NOTE =
  "bat: relative batting rating, higher is better. bowl_cost (say \"bowling cost\"), for those who bowl: the average of economy and balls per wicket, lower is better; about 8 to 12 is elite, 15 to 20 a typical specialist, 50 or more barely bowls.";

/** Roles that do not bowl. Their bowling rating is only the average they were shrunk to. */
const BATS_ONLY = ["pure_bat", "keeper_bat"];

/** A player as the agents and the page see it: no ids, no internal fields. */
export function playerView(p) {
  return {
    name: p.name,
    role: p.role,
    keeper: !!p.is_keeper,
    bat_rating: p.bat_rating === undefined ? null : Math.round(p.bat_rating * 10) / 10,
    bowl_cost: BATS_ONLY.includes(p.role) ? null : bowlCost(p.bowl_rating),
    rated: p.rated !== false,
    recent_matches: p.recent_matches ?? null,
  };
}

/**
 * Two players' ratings in words, with the comparison written out: a small model once said
 * that 94.1 is higher than 97.9.
 *
 * :param a, b: playerView() objects.
 */
export function ratingsInWords(a, b) {
  const said = [];
  const unrated = [a, b].filter((p) => !p.rated).map((p) => p.name);
  if (unrated.length) {
    said.push(`${unrated.join(" and ")} ${unrated.length > 1 ? "have" : "has"} too little data for a rating, so ratings cannot separate them.`);
  } else {
    const [hi, lo] = a.bat_rating >= b.bat_rating ? [a, b] : [b, a];
    said.push(
      hi.bat_rating === lo.bat_rating
        ? `Their batting ratings are level at ${hi.bat_rating}.`
        : `${hi.name} has the higher batting rating, ${hi.bat_rating} to ${lo.bat_rating}.`,
    );
    const bowlers = [a, b].filter((p) => !BATS_ONLY.includes(p.role)).sort((x, y) => x.bowl_cost - y.bowl_cost);
    if (bowlers.length === 1) said.push(`Only ${bowlers[0].name} bowls (bowling cost ${bowlers[0].bowl_cost}, where lower is better).`);
    if (bowlers.length === 2) {
      const [best, other] = bowlers;
      said.push(
        best.bowl_cost === other.bowl_cost
          ? `Their bowling costs are level at ${best.bowl_cost}.`
          : `${best.name} has the better bowling cost, ${best.bowl_cost} to ${other.bowl_cost} (lower is better).`,
      );
    }
  }
  const keepers = [a, b].filter((p) => p.keeper).map((p) => p.name);
  if (keepers.length) said.push(keepers.length === 2 ? "Both keep wicket." : `${keepers[0]} keeps wicket.`);
  return said.join(" ");
}

/** One player's ratings in words. */
export function ratingInWords(p) {
  if (!p.rated) return "too little data for a rating";
  const bowls = p.bowl_cost !== null && `bowling cost ${p.bowl_cost} (lower is better)`;
  return [`batting rating ${p.bat_rating}`, bowls, p.keeper && "keeps wicket"].filter(Boolean).join(", ");
}

/**
 * Put two players side by side.
 *
 * :param a, b: playerView() objects, each with `place`, where the player stands on the page.
 */
export function compareTwo(a, b) {
  return {
    ok: true,
    summary:
      `${ratingsInWords(a, b)} ${a.name} is ${a.place}; ${b.name} is ${b.place}. ` +
      "When it picks an XI, the optimiser also weighs bowling, keeping and where each player usually bats.",
    note: "Ratings come from recent men's T20 matches.",
  };
}

/** The fields /simulate, /predict and /compare accept for a player. */
export function playerIn(p) {
  const { player_id, name, role, bat_rating, bowl_rating, is_keeper, is_overseas, bat_hand, bowl_type } = p;
  return { player_id, name, role, bat_rating, bowl_rating, is_keeper, is_overseas, bat_hand, bowl_type };
}

let teamsPromise = null;

/**
 * The men's T20 teams with line-ups in the last 12 months, most matches first. Cached for
 * the page's life; a failure is not cached.
 */
export function listTeams() {
  if (!teamsPromise) {
    teamsPromise = api(`/teams?format=${FORMAT}&gender=${GENDER}&limit=200`).then(
      (rows) => rows.map((t) => ({ team: t.team, recent_matches: t.recent_matches })),
      (error) => {
        teamsPromise = null;
        throw error;
      },
    );
  }
  return teamsPromise;
}

/**
 * Find a team by name, ignoring case and spaces at the ends.
 *
 * :return: {ok: true, team} with the API's spelling, or a refusal that suggests close names.
 */
export async function resolveTeam(name, label = "team") {
  const teams = (await listTeams()).map((t) => t.team);
  const wanted = String(name || "").trim().toLowerCase();
  const exact = teams.find((t) => t.toLowerCase() === wanted);
  if (exact) return { ok: true, team: exact };
  // Cricsheet withholds these matches (https://cricsheet.org/withheld-matches); say so rather
  // than call the team unknown.
  if (wanted === "afghanistan") {
    return refuse("Cricsheet, the source of XI-Lab's match data, has withheld men's Afghanistan matches since November 2024, so there is no Afghanistan squad. Tell the visitor that and offer another team.");
  }
  const close = wanted.length >= 2 ? teams.filter((t) => t.toLowerCase().includes(wanted) || wanted.includes(t.toLowerCase())) : [];
  return refuse(
    close.length
      ? `Unknown ${label} "${name}". Did you mean: ${close.slice(0, 6).join(", ")}?`
      : `Unknown ${label} "${name}". Call website_list_teams for the ${teams.length} men's T20 teams with recent matches.`,
  );
}

/** A team's players from its line-ups in the last SQUAD_MONTHS months, most appearances first. */
export async function loadSquad(team, { signal } = {}) {
  const data = await api(`/teams/${encodeURIComponent(team)}/squad?format=${FORMAT}&gender=${GENDER}&months=${SQUAD_MONTHS}`, undefined, { signal });
  return data.players;
}

/**
 * Read the calibrated match model's view of a prediction (the `model` object of /simulate,
 * /compare or /predict) for team1.
 */
export function readForecast(model, team1, team2) {
  if (!model) return null;
  const pick = model.confident_pick || {};
  const firm = pick.pick === "team1" ? team1 : pick.pick === "team2" ? team2 : null;
  return {
    team: team1,
    opponent: team2,
    win_chance: pct(model.team1_win_prob),
    opponent_win_chance: pct(model.team2_win_prob),
    team_win_prob: model.team1_win_prob,
    firm_call: firm,
    firm_call_cutoff: pick.cutoff == null ? null : pct(pick.cutoff),
    firm_call_record:
      pick.cutoff == null
        ? "No firm-call rule for this format."
        : `A firm call needs one side at ${pct(pick.cutoff)} or more. On held-out 2026 matches such calls were right ${pct(pick.holdout_accuracy)} of the time and covered ${pct(pick.holdout_coverage)} of matches.`,
    reading: firm
      ? `Firm call: ${firm}.`
      : `Too close for a firm call: neither side reaches ${pick.cutoff == null ? "the cut-off" : pct(pick.cutoff)}.`,
    moment: model.moment === "post_toss" ? "after the toss" : "before the toss",
    model_version: model.model_version,
    data_through: model.data_through,
    warnings: model.warnings || [],
  };
}

/** Both win chances and the call, as the page's own answers and the agents give them. */
export const chancesIn = (f) => `**${f.team} ${f.win_chance}, ${f.opponent} ${f.opponent_win_chance}.** ${f.reading}`;

/**
 * Ask the calibrated match model about two XIs.
 *
 * :param toss: "bat" (team1 bats first), "bowl" or "undecided".
 */
export async function predict(xi1, xi2, team1, team2, toss, { signal } = {}) {
  const model = await getOrPost(
    "/match/predict",
    { format: FORMAT, gender: GENDER, team: team1, opponent: team2, months: SQUAD_MONTHS, toss_decision: tossParam(toss), xi: xi1.map((p) => p.player_id) },
    "/predict",
    {
      format: FORMAT,
      gender: GENDER,
      team1: xi1.map(playerIn),
      team2: xi2.map(playerIn),
      team1_name: team1,
      team2_name: team2,
      toss_decision: toss === "undecided" ? null : toss,
    },
    { signal },
  );
  return readForecast(model, team1, team2);
}

/**
 * Order an XI the way /recommend says it bats, and note each bowler's overs.
 *
 * :return: The squad entries in batting order, each with `overs` (0 when it does not bowl).
 */
export function orderXI(result, squad) {
  const byId = new Map(squad.map((p) => [p.player_id, p]));
  const ids = (result.batting_order && result.batting_order.length === 11 ? result.batting_order : result.xi.map((p) => p.player_id));
  const xi = ids.map((id) => byId.get(id)).filter(Boolean);
  if (xi.length !== 11) return result.xi.map((p) => byId.get(p.player_id)).filter(Boolean);
  return xi;
}

/**
 * Run the optimiser for a team's recent squad (its 30 most-capped players of the last
 * SQUAD_MONTHS months, as loadSquad gives them) against an opponent.
 */
export function recommend(team, squad, opponent, pitch, toss, { signal } = {}) {
  return getOrPost(
    "/match/recommend",
    { format: FORMAT, gender: GENDER, team, opponent, months: SQUAD_MONTHS, pitch_condition: pitch, toss_decision: tossParam(toss), max_overseas: 11 },
    "/recommend",
    {
      format: FORMAT,
      gender: GENDER,
      pitch_condition: pitch,
      squad: squad.slice(0, 30).map(playerIn),
      opponent_team: opponent,
      opponent_months: SQUAD_MONTHS,
      toss_decision: toss === "undecided" ? null : toss,
      max_overseas: 11,
    },
    { signal },
  );
}

/**
 * Compare two versions of an XI against the same opponent: the simulator's paired
 * difference with its 95% range, and the calibrated model's change.
 */
export async function compareXIs(xiA, xiB, opponentXI, team, opponent, pitch, toss, { signal } = {}) {
  const outgoing = xiB.find((p) => !xiA.includes(p));
  const incoming = xiA.find((p) => !xiB.includes(p));
  const r = await getOrPost(
    "/match/compare",
    {
      format: FORMAT,
      gender: GENDER,
      team,
      opponent,
      months: SQUAD_MONTHS,
      pitch_condition: pitch,
      toss_decision: tossParam(toss),
      xi: xiB.map((p) => p.player_id),
      out: outgoing.player_id,
      in: incoming.player_id,
      n_sims: 10000,
    },
    "/compare",
    {
      format: FORMAT,
      gender: GENDER,
      pitch_condition: pitch,
      toss_decision: toss === "undecided" ? null : toss,
      team1_a: xiA.map(playerIn),
      team1_b: xiB.map(playerIn),
      opponent: opponentXI.map(playerIn),
      team1_name: team,
      opponent_name: opponent,
      n_sims: 10000,
    },
    { signal },
  );
  const unclear = r.ci_lower <= 0 && r.ci_upper >= 0;
  return {
    simulated_change_points: round1(r.delta_wp),
    simulated_range_points: [round1(r.ci_lower), round1(r.ci_upper)],
    verdict: unclear ? "no clear difference" : r.delta_wp > 0 ? "swap looks better" : "swap looks worse",
    model_change_points: r.model_delta_wp == null ? null : round1(r.model_delta_wp),
    model_win_chance_after: r.model_team_a ? pct(r.model_team_a.team1_win_prob) : null,
    simulations: r.n_sims,
    ...(r.swap_value && accountOf(r.swap_value, round1(r.delta_wp), team, incoming.name, outgoing.name)),
    warnings: r.warnings || [],
  };
}

/** Points a swap must gain in all for the optimiser to make it: min_gain in params.yaml. */
const WORTH_A_SWAP = 0.5;
const signed = (n) => (n > 0 ? `+${n}` : `${n}`);

/**
 * Why the optimiser makes a swap, or not. Beside the simulation it counts the players'
 * records and how often the team has been picking them, so a swap that the simulator likes
 * can still lose.
 *
 * :param value: swap_value of GET /match/compare.
 * :param simulated: The simulator's change, in points.
 * :return: {reason, worth_it}
 */
function accountOf(value, simulated, team, incoming, outgoing) {
  const stays = `so ${outgoing} keeps the place.`;
  if (value.short_of) return { reason: `It would leave the XI with ${value.short_of}, ${stays}`, worth_it: false };
  const [record, selection] = [round1(value.record), round1(value.selection)];
  // Added up from the rounded figures, so that the sum shown is right.
  const total = Math.round((simulated + record + selection) * 10) / 10;
  const worth_it = total >= WORTH_A_SWAP;
  return {
    reason:
      `The optimiser also counts the players' records (${signed(record)}) and how often ${team} have picked them lately (${signed(selection)}): ` +
      `${signed(total)} in all, ${worth_it ? "so the swap is worth making." : stays}`,
    worth_it,
  };
}

let recordPromise = null;

/** The calibrated model's published track record, from /results. Cached; failures are not. */
export function modelRecord() {
  if (!recordPromise) {
    recordPromise = api(`/results?format=${FORMAT}&gender=${GENDER}`).then(
      (r) => {
        const cp = r.confident_picks || {};
        const hold = cp.holdout_2026 || {};
        const firm = cp.cutoff != null && hold.accuracy != null;
        const overall = r.accuracy == null ? null : pct(r.accuracy);
        // The 95% ranges are written into the summary: left as separate fields, a model once
        // turned them into its own (wrong) "±" figure.
        const range = (ci) => (Array.isArray(ci) && ci.length === 2 ? ` (95% range ${pct(ci[0])} to ${pct(ci[1])})` : "");
        const overallText = `${overall ?? "an unknown share"}${overall ? range(r.accuracy_ci95) : ""}`;
        return {
          format: "men's T20",
          // Firm calls lead: they are the winners the site names. Overall accuracy stays beside them.
          summary: firm
            ? `When the model names a winner it was right ${pct(hold.accuracy)}${range(hold.accuracy_ci95)} of the time on held-out matches it never trained on. It named one in ${pct(hold.coverage)} of them; the rest were too close to call. Across every held-out match it was right ${overallText} of the time.`
            : `On held-out matches it never trained on, the model was right ${overallText} of the time. It makes no firm calls for this format.`,
          firm_call_accuracy: hold.accuracy == null ? null : pct(hold.accuracy),
          firm_call_coverage: hold.coverage == null ? null : pct(hold.coverage),
          firm_calls_held_out: hold.n ?? null,
          firm_call_cutoff: cp.cutoff == null ? null : pct(cp.cutoff),
          firm_call_rule: cp.rule || null,
          accuracy: overall,
          accuracy_range_95: Array.isArray(r.accuracy_ci95) ? r.accuracy_ci95.map(pct) : null,
          held_out_period: r.test_period || null,
          held_out_matches: r.test_matches || 0,
          brier_score: r.brier_score ?? null,
          coin_flip_brier: r.baseline_brier ?? 0.25,
          model: r.model_type || null,
          model_version: r.model_version || null,
          serving: r.serving_trained_through
            ? `These scores belong to the version that never saw the held-out matches. Today's forecasts use the same model refitted on matches up to ${r.serving_trained_through}, which has no held-out score yet.`
            : null,
          note: "Win chances come from the calibrated match model. Swap tests also use the ball-by-ball simulator, whose own win chances are less accurate, so read them as comparisons only. Not betting advice.",
        };
      },
      (error) => {
        recordPromise = null;
        throw error;
      },
    );
  }
  return recordPromise;
}

/** Check a pitch and toss value, returning a refusal or null. */
export function checkConditions(pitch, toss) {
  if (!PITCHES.includes(pitch)) return refuse(`Pitch must be one of: ${PITCHES.join(", ")}`);
  if (!TOSSES.includes(toss)) return refuse(`Toss must be one of: ${TOSSES.join(", ")}`);
  return null;
}

/** Resolve both teams, refusing unknown or identical ones. */
export async function resolveMatch(team, opponent) {
  const a = await resolveTeam(team, "team");
  if (!a.ok) return a;
  const b = await resolveTeam(opponent, "opponent");
  if (!b.ok) return b;
  if (a.team === b.team) return refuse("A team cannot play itself");
  return { ok: true, team: a.team, opponent: b.team };
}

const tooFew = (team) => refuse(`${team} has fewer than 11 players in its line-ups from the last ${SQUAD_MONTHS} months`);

/**
 * Forecast a match from each side's 11 most-capped players of the last SQUAD_MONTHS
 * months. Changes nothing.
 */
export async function forecastMatch({ team, opponent, toss = "undecided" }, { signal } = {}) {
  const bad = checkConditions("auto", toss);
  if (bad) return bad;
  const match = await resolveMatch(team, opponent);
  if (!match.ok) return match;
  const [a, b] = await Promise.all([loadSquad(match.team, { signal }), loadSquad(match.opponent, { signal })]);
  if (a.length < 11) return tooFew(match.team);
  if (b.length < 11) return tooFew(match.opponent);
  const forecast = await predict(a.slice(0, 11), b.slice(0, 11), match.team, match.opponent, toss, { signal });
  const first = toss === "undecided" ? "" : `, with ${match.team} ${toss === "bat" ? "batting" : "bowling"} first`;
  return {
    ok: true,
    summary: `${chancesIn(forecast)} This uses each side's 11 most-capped players of the last ${SQUAD_MONTHS} months${first}.`,
    ...forecast,
    toss: toss,
    note: "An estimate from a calibrated model, not a certainty, and not betting advice.",
  };
}

/** A team's recent squad, with roles and ratings. Changes nothing. */
export async function squadOf({ team }, { signal } = {}) {
  const found = await resolveTeam(team, "team");
  if (!found.ok) return found;
  const players = await loadSquad(found.team, { signal });
  return {
    ok: true,
    team: found.team,
    window: `line-ups in the last ${SQUAD_MONTHS} months, most appearances first`,
    players: players.map(playerView),
    note: `${RATINGS_NOTE} An unrated player has too little data.`,
  };
}

/**
 * Pick the best XI for a match without any page: the optimiser's XI in batting order,
 * its bowling plan and the calibrated forecast. Changes nothing. Takes up to a minute.
 */
export async function suggestXI({ team, opponent, pitch = "auto", toss = "undecided" }, { signal } = {}) {
  const bad = checkConditions(pitch, toss);
  if (bad) return bad;
  const match = await resolveMatch(team, opponent);
  if (!match.ok) return match;
  const [squad, opp] = await Promise.all([loadSquad(match.team, { signal }), loadSquad(match.opponent, { signal })]);
  if (squad.length < 11) return tooFew(match.team);
  if (opp.length < 11) return tooFew(match.opponent);
  const result = await recommend(match.team, squad, match.opponent, pitch, toss, { signal });
  const xi = orderXI(result, squad);
  const forecast = await predict(xi, opp.slice(0, 11), match.team, match.opponent, toss, { signal });
  return {
    ok: true,
    team: match.team,
    opponent: match.opponent,
    pitch,
    toss,
    summary: chancesIn(forecast),
    xi_in_batting_order: xi.map((p) => ({ ...playerView(p), overs: (result.bowling_plan || {})[p.player_id] || 0 })),
    forecast,
    opponent_basis: `${match.opponent}'s 11 most-capped players in the last ${SQUAD_MONTHS} months.`,
    warnings: result.warnings || [],
    note: "Picked by XI-Lab's optimiser and simulator. The win chance is an estimate from a calibrated model, not betting advice.",
  };
}
