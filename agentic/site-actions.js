// The page operations the agents may call. Each wraps a method the page's own buttons
// also use (App.page in app.js), or a shared read from shared-actions.js.
import { App } from "./app.js";
import { sharedReads } from "./shared-actions.js";
import { PITCHES, RATINGS_NOTE, TOSSES } from "./xi-api.js";

const none = { type: "object", properties: {}, additionalProperties: false };
const text = (description) => ({ type: "string", minLength: 1, maxLength: 80, description });
const swapSchema = {
  type: "object",
  additionalProperties: false,
  required: ["out", "in"],
  properties: {
    out: text("Exact name of a player in the XI, from website_get_selection_state."),
    in: text("Exact name of a player on the bench, from website_get_selection_state."),
  },
};

// What the agents read of the page. Every model call in a turn resends every earlier
// tool result, and a free tier's tokens per minute (8,000 on Groq) run out within one
// turn, so the agents get a compact view: no option lists they already have in the tool
// schemas, short player entries, no bench before there is an XI, and a forecast without
// the fields only the page uses. The page's own state (App.page.getState) is unchanged.
export function agentPlayer(p, overs) {
  const out = { name: p.name, role: p.role, bat: p.bat_rating, bowl_cost: p.bowl_cost };
  if (overs !== undefined && overs !== null) out.overs = overs;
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
  const out = {
    bench_player_in: t.in,
    xi_player_out: t.out,
    summary:
      `${t.in} (from the bench) for ${t.out} (in the XI): ${t.verdict}. Simulator ${sign(t.simulated_change_points)} ` +
      `points (95% range ${t.simulated_range_points.join(" to ")}) over ${t.simulations} paired matches; ${model}.`,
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

export function agentState(state) {
  if (!state || state.ok === false) return state;
  const out = { version: state.version, team: state.team, opponent: state.opponent, pitch: state.pitch, toss: state.toss };
  if (state.busy) out.busy = state.busy;
  if (state.xi?.length) {
    out.xi_in_batting_order = state.xi.map((p) => agentPlayer(p, p.overs));
    // Lists to quote: asked for the top three, a small model once skipped the openers.
    out.top_three = state.xi.slice(0, 3).map((p) => p.name);
    out.keeper = state.xi.find((p) => p.keeper)?.name;
    out.bowling_plan = state.bowling_plan;
    out.bench = state.bench.map((p) => agentPlayer(p));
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
    execute: async (args) => agentState(await App.page.setContext(args)),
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
    execute: async (args, context) => agentState(await App.page.pickFor(args, { signal: context?.signal })),
  });
  actions.register({
    name: "test_swap",
    description:
      "Test swapping one XI player for one bench player: the simulator's paired change in win chance with its 95% range and verdict, and the calibrated model's change. The XI is not changed.",
    effect: "read",
    inputSchema: swapSchema,
    execute: async (args) => agentSwap(await App.page.testSwap(args.out, args.in)),
  });
  actions.register({
    name: "apply_swap",
    description:
      "Change the page's XI by swapping one player, and update the forecast. Call it only when the visitor asks for that change.",
    effect: "write",
    inputSchema: swapSchema,
    execute: async (args) => agentState(await App.page.applySwap(args.out, args.in)),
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
    execute: (args) => App.page.publish(args.expectedVersion),
  });
  const shared = sharedReads();
  actions.register(shared.listTeams);
  actions.register(shared.getSquad);
  actions.register(shared.forecastMatch);
  actions.register(shared.getModelRecord);
  actions.register(shared.getPublicLog);
}
