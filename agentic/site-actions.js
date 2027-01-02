// The page operations the agents may call. Each wraps a method the page's own buttons
// also use (App.page in app.js), or a shared read from shared-actions.js.
import { App, ROLE_LABELS } from "./app.js";
import { sharedReads } from "./shared-actions.js";
import { invented, simpleRequest, withoutInvented } from "./site-answer.js";
import { chancesIn, PITCHES, playerView, RATINGS_NOTE, TOSSES } from "./xi-api.js";

const none = { type: "object", properties: {}, additionalProperties: false };
const text = (description) => ({ type: "string", minLength: 1, maxLength: 80, description });
const swapNames = {
  out: text("A player in the page's XI."),
  in: text("A player on the page's bench."),
};
const swapSchema = {
  type: "object",
  additionalProperties: false,
  required: ["out", "in"],
  properties: swapNames,
};

/** A player's role as the visitor reads it: a model quotes what it is given. */
const roleOf = (p) => (ROLE_LABELS[p.role] || p.role).toLowerCase();

// What the agents read of the page. Every model call in a turn resends every earlier
// tool result, and a free tier's tokens per minute (8,000 on Groq) run out within one
// turn, so the agents get a compact view: no option lists they already have in the tool
// schemas, short player entries, no bench before there is an XI, and a forecast without
// the fields only the page uses. The page's own state (App.page.getState) is unchanged.
export function agentPlayer(p) {
  const out = { name: p.name, role: roleOf(p), bat: p.bat_rating };
  if (p.bowl_cost !== null && p.bowl_cost !== undefined) out.bowl_cost = p.bowl_cost;
  if (p.keeper) out.keeper = true;
  if (p.rated === false) out.unrated = true;
  return out;
}

export function agentForecast(f) {
  if (!f) return null;
  const out = {
    win_chance: f.win_chance,
    opponent_win_chance: f.opponent_win_chance,
    firm_call: f.firm_call,
    reading: f.reading,
    moment: f.moment,
    firm_call_record: f.firm_call_record,
  };
  if (f.warnings?.length) out.warnings = f.warnings;
  return out;
}

// A swap test for the agents. The page's "out" and "in" read as "left out" to a model,
// which then named the XI player as the one who missed out, so the names say which side
// each player is on, and a sentence gives the result to quote.
export function agentSwap(t) {
  if (!t || t.ok === false) return t;
  const sign = (n) => (n > 0 ? `+${n}` : `${n}`);
  const model =
    t.model_change_points == null
      ? "the calibrated model gave no change"
      : `calibrated model ${sign(t.model_change_points)} points, to ${t.model_win_chance_after}`;
  // The visitor asked why someone is not in the XI, or whether to change it.
  const better = t.worth_it ?? t.verdict === "swap looks better";
  const closing = [t.reason || (better ? "" : `So ${t.out} keeps the place.`), better && `Ask for this swap to put ${t.in} in.`].filter(Boolean).join(" ");
  const out = {
    bench_player_in: t.in,
    xi_player_out: t.out,
    ratings: t.ratings,
    summary:
      `${t.in} (from the bench) for ${t.out} (in the XI): ${t.verdict}. Simulator ${sign(t.simulated_change_points)} ` +
      `points (95% range ${t.simulated_range_points.join(" to ")}) over ${t.simulations} paired matches; ${model}. ${closing}`,
    verdict: t.verdict,
    simulated_change_points: t.simulated_change_points,
    simulated_range_points: t.simulated_range_points,
    model_change_points: t.model_change_points,
    model_win_chance_after: t.model_win_chance_after,
  };
  if (t.warnings?.length) out.warnings = t.warnings;
  if (t.ok) out.ok = true;
  return out;
}

const BATTING_ORDER = "The XI bats in the order of each player's usual place, so some bat lower here than they usually do. The order cannot be changed or tested here.";

export function agentState(state) {
  if (!state || state.ok === false) return state;
  const out = { version: state.version, team: state.team, opponent: state.opponent, pitch: state.pitch, toss: state.toss };
  if (state.busy) out.busy = state.busy;
  if (state.xi?.length) {
    out.xi_in_batting_order = state.xi.map(agentPlayer);
    // Lists to quote: asked for the top three, a small model once skipped the openers.
    out.top_three = state.xi.slice(0, 3).map((p) => p.name);
    // A keeper-batter before someone who only sometimes keeps.
    out.keeper = (state.xi.find((p) => p.role === "keeper_bat") ?? state.xi.find((p) => p.keeper))?.name ?? "none on record";
    out.batting_order = BATTING_ORDER;
    out.overs = state.xi.filter((p) => p.overs).map((p) => `${p.name} ${p.overs}`).join(", ") || state.bowling_plan;
    out.bench = state.bench.map(agentPlayer);
    // The swaps the optimiser came closest to making: who missed out is not a guess.
    if (state.closest_calls?.length) out.closest_calls = state.closest_calls.slice(0, 3).map(inWords);
    out.forecast = agentForecast(state.forecast);
    out.opponent_basis = state.opponent_basis;
    out.ratings = RATINGS_NOTE;
  } else {
    out.xi_in_batting_order = [];
    out.squad_size = state.bench?.length ?? 0;
    out.next = "No XI yet: website_pick_xi picks one.";
  }
  if (state.last_swap_test) out.last_swap_test = agentSwap(state.last_swap_test);
  if (state.last_published) out.last_published = state.last_published;
  if (state.warnings?.length) out.warnings = state.warnings;
  if (state.ok) out.ok = true;
  return out;
}

/**
 * A new XI for the agents: the answer in words, and what a question about it may need. The
 * bench is left out, because a model listed it when asked who missed out.
 *
 * :param before: A sentence to put first, such as the swap just made.
 */
export function agentPick(state, before = "") {
  const seen = agentState(state);
  if (!seen?.xi_in_batting_order?.length) return seen;
  const { bench, keeper, top_three, overs, forecast, last_published, ...rest } = seen;
  const summary = [
    before,
    forecast ? chancesIn({ ...forecast, team: seen.team, opponent: seen.opponent }) : "",
    `Keeper: ${keeper}. Top three: ${top_three.join(", ")}.`,
    `Overs: ${overs}.`,
  ];
  return { summary: summary.filter(Boolean).join("\n\n"), ...rest };
}

const KEEPING = /\b(?:keep(?:s|er|ers|ing)?|wicket-?keep\w*|glove\w*|behind the stumps)\b/i;
const BOWLING = /\b(?:bowl\w*|overs|spin\w*|seam\w*|pace|wicket-taking|all-?round\w*)\b/i;
// The agents are not told how anyone bowls.
const STYLE = /\b(?:(?:leg|off|wrist|finger)[- ]?spin\w*|(?:left|right)[- ]arm\w*|\w*spinners?|seamers?|pacers?|(?:fast|quick|pace)[- ]?bowl\w*)\b/i;
const BATTING = /\b(?:bats|batting|(?:better|stronger|finer) bat(?:ter)?|order|hit(?:s|ter|ting)|finish\w*)\b/i;

/**
 * The challenger's argument, without any sentence that the data does not bear out: one
 * with a figure that is not either player's rating, one that credits the bench player
 * with keeping they do not do, or with batting or bowling that is rated below the XI
 * player's, and one that says how they bowl or calls an all-rounder a specialist. The page
 * adds the ratings and the result.
 *
 * :param incoming, outgoing: playerView() of the bench player and the XI player.
 */
export function checkedCase(argument, incoming, outgoing) {
  const own = new Set([incoming, outgoing].flatMap((p) => [p.bat_rating, p.bowl_cost]).map(String));
  // Small whole numbers count places, overs or players, as in "the top 3".
  const known = (n) => own.has(n) || (/^\d+$/.test(n) && Number(n) <= 20);
  const bowls = incoming.bowl_cost !== null && (outgoing.bowl_cost === null || incoming.bowl_cost <= outgoing.bowl_cost);
  const bats = incoming.bat_rating >= outgoing.bat_rating;
  // "A batting all-rounder" only names a role.
  const claims = (s) => s.toLowerCase().replaceAll(`a ${roleOf(incoming)}`, "").replaceAll(`a ${roleOf(outgoing)}`, "");
  return String(argument || "")
    .split(/(?<=[.!?])\s+|\n+/)
    .filter((s) => (s.match(/\d+(?:\.\d+)?/g) || []).every(known))
    .filter((s) => incoming.keeper || !KEEPING.test(claims(s)))
    .filter((s) => bowls || !BOWLING.test(claims(s)))
    .filter((s) => bats || !BATTING.test(claims(s)))
    .filter((s) => !STYLE.test(s) && !(/\bspecialist\b/i.test(s) && incoming.role.endsWith("allrounder")))
    .join(" ")
    .trim();
}

/** A swap to argue for, in one line. */
const inWords = (swap) => `${swap.in} for ${swap.out}. ${swap.ratings}`;

/**
 * What this site means by its own terms, for a message that uses one: [pattern, words].
 * Left to itself a small model called a firm call "statistically significant".
 */
const TERMS = [
  [/\bfirm\b|too close/i, () => App.page.forecast?.firm_call_record
    || "A firm call names a winner, because one side's win chance reaches the model's cut-off. Below it a match is too close to call."],
  [/\b(?:opens?|opening|openers?|order|position|(?:lower|higher) (?:down|up))\b/i, () => BATTING_ORDER],
  [/\bratings?\b|bowling cost/i, () => RATINGS_NOTE],
  [/optimi[sz]er|simulat/i, () =>
    "The optimiser builds an XI from the players' batting and bowling records, with a wicketkeeper and enough bowlers. Then it tries bench swaps in matches simulated ball by ball, and keeps those that gain enough. It also counts how often the team has been picking each player."],
  [/calibrat/i, () => "A calibrated win chance can be read as a frequency: a side given 70% should win about 70 such matches in 100."],
  [/\bdata\b|cricsheet|up to date/i, () =>
    `Players, ratings and forecasts come from Cricsheet's ball-by-ball records of men's T20 matches${App.page.forecast ? ` to ${App.page.forecast.data_through}` : ""}. Nothing here is live.`],
];

/**
 * What an agent is told with its request, so that it need not ask or guess: where the
 * players stand whom the message names, and what a term in it means. The challenger also
 * gets the page and the swap to argue for.
 */
export function brief(agent, message = "") {
  const { notes, swap } = App.page.named(message);
  if (agent !== "challenger") notes.push(...TERMS.filter(([pattern]) => pattern.test(message)).map(([, words]) => words()));
  const said = notes.length ? `(From the page, not the visitor: ${notes.join(" ")})` : "";
  if (agent !== "challenger") return said;
  const { closest_calls, ...state } = agentState(App.page.getState());
  const page = swap ? { argue_for: inWords(swap), ...state } : { closest_calls, ...state };
  return [said, `The page now: ${JSON.stringify(page)}`].filter(Boolean).join("\n\n");
}

/** Simple requests that a model cannot answer without the action, when the teams exist. */
const MUST_CALL = ["pick_xi", "forecast_match", "get_model_record", "get_public_log"];
/** Whether a name is a team's, or stands for the page's team as in "the XI". */
const isTeam = (name) => ["the", "a", "an", "my", "our", ...App.page.teams].some((t) => t.toLowerCase() === name.trim().toLowerCase());
const NO_FIGURE = "XI-Lab's data has no figure for that. Ask me for an XI, a forecast, a swap test or two players side by side.";

/**
 * Check an answer that a model wrote itself, before the visitor sees it.
 *
 * :param agent: The agent that wrote it.
 * :param request: The visitor's message, or "" when they have added to it since.
 * :param text: The answer.
 * :param messages: All that the model was given, this message's tool results included.
 * :return: "" when it may stand. Otherwise {ask, text}: what to tell the model so that it
 *   answers again, or "" not to ask, and the answer to give if it does no better.
 */
export function check({ agent, request, text, messages }) {
  const given = messages.map((m) => m.content || "").join("\n");
  const figures = invented(text, given);
  const kept = figures.length ? withoutInvented(text, given) || NO_FIGURE : text;
  // Without a tool result, what the model says of the data is from its memory.
  const called = messages.some((m) => m.role === "tool");
  if (agent === "challenger" && !called && given.includes('"argue_for"')) {
    return { ask: "(You tested nothing. Call website_test_swap for the swap in argue_for, with your case.)", text: kept };
  }
  const asked = agent !== "challenger" && !called && simpleRequest(request);
  if (asked?.action === "compare_players") {
    const { compared } = App.page.named(request);
    if (compared) return { ask: "", text: compared };
  }
  if (MUST_CALL.includes(asked?.action) && asked.names.every(isTeam)) {
    return { ask: `(You called no tool. Call website_${asked.action}, then answer.)`, text: kept };
  }
  if (!figures.length) return "";
  return { ask: `(No result gives ${figures.join(" or ")}. Call the tool that does, or answer without figures of your own.)`, text: kept };
}

const PITCH_FIELD = { type: "string", enum: PITCHES };
const TOSS_FIELD = { type: "string", enum: TOSSES };

/** Tell the page what each action returned, so the chat can draw it. The agent's copy is unchanged. */
function announced(definition) {
  return {
    ...definition,
    execute: async (args, context) => {
      const result = await definition.execute(args, context);
      App.page.onAction(definition.name, result);
      return result;
    },
  };
}

/**
 * A forecast for the match whose XI is on the page gives another figure than the page,
 * because it is for other players. Say so in the result, for the agents to pass on.
 */
export function besidePageXI(forecast, state) {
  if (forecast.ok === false || !state.forecast) return forecast;
  const pair = (a, b) => [a, b].sort().join("|");
  if (pair(forecast.team, forecast.opponent) !== pair(state.team, state.opponent)) return forecast;
  const why = `The page shows ${state.team} ${state.forecast.win_chance}, because that is for the XI picked there.`;
  return { ...forecast, summary: `${forecast.summary} ${why}` };
}

export function registerActions(registry) {
  const actions = { register: (definition) => registry.register(announced(definition)) };
  actions.register({
    name: "get_selection_state",
    description:
      "Read the page: both teams, pitch, toss, the XI in batting order with overs, the bench with ratings, the calibrated forecast with its firm call, the last swap test, the last published XI and the version. Changes nothing.",
    effect: "read",
    inputSchema: none,
    execute: () => agentState(App.page.getState()),
  });
  actions.register({
    name: "choose_match",
    description:
      "Set the match on the page without picking an XI. It clears the XI. Call it only when the visitor asks to set a match but not for an XI yet: website_pick_xi sets the match itself.",
    effect: "write",
    inputSchema: {
      type: "object",
      additionalProperties: false,
      required: ["team", "opponent", "pitch", "toss"],
      properties: {
        team: text("The visitor's team, as website_list_teams spells it."),
        opponent: text("The opposing team, as website_list_teams spells it."),
        pitch: { ...PITCH_FIELD, description: "Use auto if the visitor did not say." },
        toss: { ...TOSS_FIELD, description: "What the visitor's team does first. Use undecided if the visitor did not say." },
      },
    },
    execute: async (args) => {
      const state = agentState(await App.page.setContext(args));
      return state.ok === false ? state : { summary: `The match is set to ${state.team} v ${state.opponent}. Ask for an XI when you are ready.`, ...state };
    },
  });
  actions.register({
    name: "pick_xi",
    description:
      "Set the match the visitor names, run the optimiser and show the recommended XI, its bowling plan and the calibrated forecast on the page. Pass only what the visitor said; with nothing passed it picks for the page's current match. Call it only when the visitor asks for an XI.",
    effect: "write",
    timeoutMs: 150000,
    inputSchema: {
      type: "object",
      additionalProperties: false,
      properties: {
        team: text("The visitor's team."),
        opponent: text("The opposing team."),
        pitch: PITCH_FIELD,
        toss: { ...TOSS_FIELD, description: "What the visitor's team does first." },
      },
    },
    execute: async (args, context) => agentPick(await App.page.pickFor(args, { signal: context?.signal })),
  });
  actions.register({
    name: "test_swap",
    description:
      "Test swapping one XI player for one bench player: the simulator's paired change in win chance with its 95% range and verdict, and the calibrated model's change. The XI is not changed.",
    effect: "read",
    inputSchema: {
      ...swapSchema,
      properties: {
        ...swapNames,
        case: { type: "string", maxLength: 1000, description: "Only from the challenger: its argument for the bench player." },
      },
    },
    execute: async (args) => {
      const tested = await App.page.testSwap(args.out, args.in);
      if (tested.ok === false || args.case === undefined) return agentSwap(tested);
      const view = (name) => playerView(App.page.squad.find((p) => p.name === name));
      return { ...agentSwap(tested), case: checkedCase(args.case, view(tested.in), view(tested.out)) };
    },
  });
  actions.register({
    name: "apply_swap",
    description:
      "Change the page's XI by swapping one player, and update the forecast. Call it only when the visitor asks for that change.",
    effect: "write",
    inputSchema: swapSchema,
    execute: async (args) => {
      const state = await App.page.applySwap(args.out, args.in);
      return agentPick(state, `${state.in} is in for ${state.out}.`);
    },
  });
  actions.register({
    name: "publish_xi",
    description:
      "Publish the page's XI on the site's public log, with a timestamp and fingerprint. It cannot be removed. Call it only when the visitor asks to publish. First call website_get_selection_state and pass its version.",
    effect: "irreversible",
    inputSchema: {
      type: "object",
      additionalProperties: false,
      required: ["expectedVersion"],
      properties: {
        expectedVersion: { type: "integer", minimum: 0, description: "The version from the latest website_get_selection_state in this turn." },
      },
    },
    execute: async (args) => {
      const done = await App.page.publish(args.expectedVersion);
      if (done.ok === false) return done;
      return { ...done, summary: `Published on the public log: ${done.match}, ${done.published_at.slice(0, 16).replace("T", " ")} UTC.` };
    },
  });
  actions.register({
    name: "compare_players",
    description:
      "Put two players side by side: who has the higher batting rating, the better bowling cost, who keeps, and where each stands on the page. Call it when the visitor asks whether one player is better than another, or why one is picked ahead of another.",
    effect: "read",
    inputSchema: {
      type: "object",
      additionalProperties: false,
      required: ["player", "other"],
      properties: {
        player: text("The first player."),
        other: text("The second player."),
        team: text("The first player's team, only when it is not one of the page's two teams."),
        other_team: text("The second player's team, only when it is not one of the page's two teams."),
      },
    },
    execute: (args) => App.page.comparePlayers(args),
  });
  const shared = sharedReads();
  actions.register(shared.listTeams);
  actions.register(shared.getSquad);
  actions.register({
    ...shared.forecastMatch,
    execute: async (args, context) => besidePageXI(await shared.forecastMatch.execute(args, context), App.page.getState()),
  });
  actions.register(shared.getModelRecord);
  actions.register(shared.getPublicLog);
}
