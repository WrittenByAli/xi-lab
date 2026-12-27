// The page operations the agents may call, each wrapping a method the buttons also use.
import { App } from "./app.js";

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
      "Read the teams, match conditions, XI, bench with ratings, estimated win chance, last swap test and version. Call it before answering about players or the XI.",
    effect: "read",
    inputSchema: none,
    execute: () => App.page.getState(),
  });
  actions.register({
    name: "set_match_context",
    description:
      "Set both teams, the pitch and the toss, and load the squads. This clears the XI. Call website_pick_xi afterwards.",
    effect: "write",
    inputSchema: {
      type: "object",
      additionalProperties: false,
      required: ["team", "opponent", "pitch", "toss"],
      properties: {
        team: text("The visitor's team, exactly as listed in teams."),
        opponent: text("The opposing team, exactly as listed in teams."),
        pitch: {
          type: "string",
          enum: ["auto", "balanced", "batting_friendly", "bowling_friendly", "spin_friendly", "seam_friendly"],
          description: "Pitch condition. Use auto if the visitor did not say.",
        },
        toss: {
          type: "string",
          enum: ["undecided", "bat", "bowl"],
          description: "What the visitor's team does first.",
        },
      },
    },
    execute: (args) => App.page.setContext(args),
  });
  actions.register({
    name: "pick_xi",
    description:
      "Run the optimiser for the current match and show the recommended XI on the page. Takes up to a minute.",
    effect: "write",
    inputSchema: none,
    execute: () => App.page.pickXI(),
  });
  actions.register({
    name: "test_swap",
    description:
      "Simulate swapping one XI player for one bench player and report the change in win chance with its range. The XI is not changed.",
    effect: "read",
    inputSchema: swapSchema,
    execute: (args) => App.page.testSwap(args.out, args.in),
  });
  actions.register({
    name: "apply_swap",
    description: "Change the XI by swapping one player. Call it only when the visitor asks for the change.",
    effect: "write",
    inputSchema: swapSchema,
    execute: (args) => App.page.applySwap(args.out, args.in),
  });
  actions.register({
    name: "publish_xi",
    description:
      "Announce the current XI on the site's public log. It cannot be removed. Call it only when the visitor asks. First call website_get_selection_state and pass its version.",
    effect: "irreversible",
    inputSchema: {
      type: "object",
      additionalProperties: false,
      required: ["expectedVersion"],
      properties: {
        expectedVersion: { type: "integer", minimum: 0, description: "The version from the latest read." },
      },
    },
    execute: (args) => App.page.publish(args.expectedVersion),
  });
}
