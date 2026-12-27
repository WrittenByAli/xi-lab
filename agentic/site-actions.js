// The page operations the agents may call. Each wraps a method the page's own buttons
// also use (App.page in app.js), or a shared read from shared-actions.js.
import { App } from "./app.js";
import { sharedReads } from "./shared-actions.js";
import { PITCHES, TOSSES } from "./xi-api.js";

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

export function registerActions(actions) {
  actions.register({
    name: "get_selection_state",
    description:
      "Read the page: both teams, pitch, toss, the XI in batting order with overs, the bench with ratings, the calibrated forecast with its firm call, the last swap test, the last published XI and the version. Changes nothing. Call it before answering about the page's XI.",
    effect: "read",
    inputSchema: none,
    execute: () => App.page.getState(),
  });
  actions.register({
    name: "set_match_context",
    description:
      "Set both teams, the pitch and the toss on the page and load the squads. It clears the XI and stops a pick in progress. Call it only when the visitor asks for a different match or conditions, then call website_pick_xi.",
    effect: "write",
    inputSchema: {
      type: "object",
      additionalProperties: false,
      required: ["team", "opponent", "pitch", "toss"],
      properties: {
        team: text("The visitor's team, as website_list_teams spells it."),
        opponent: text("The opposing team, as website_list_teams spells it."),
        pitch: { type: "string", enum: PITCHES, description: "Pitch condition. Use auto if the visitor did not say." },
        toss: { type: "string", enum: TOSSES, description: "What the visitor's team does first. Use undecided if the visitor did not say." },
      },
    },
    execute: (args) => App.page.setContext(args),
  });
  actions.register({
    name: "pick_xi",
    description:
      "Run the optimiser for the page's match and show the recommended XI, its bowling plan and the calibrated forecast on the page. Call it only when the visitor asks for an XI. Takes up to a minute.",
    effect: "write",
    timeoutMs: 150000,
    inputSchema: none,
    execute: (args, context) => App.page.pickXI({ signal: context?.signal }),
  });
  actions.register({
    name: "test_swap",
    description:
      "Test swapping one XI player for one bench player: the simulator's paired change in win chance with its 95% range and verdict, and the calibrated model's change. The XI is not changed.",
    effect: "read",
    inputSchema: swapSchema,
    execute: (args) => App.page.testSwap(args.out, args.in),
  });
  actions.register({
    name: "apply_swap",
    description:
      "Change the page's XI by swapping one player, and update the forecast. Call it only when the visitor asks for that change.",
    effect: "write",
    inputSchema: swapSchema,
    execute: (args) => App.page.applySwap(args.out, args.in),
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
