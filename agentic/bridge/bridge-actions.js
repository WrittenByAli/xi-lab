// The reads this site shares with other agent sites, through its action bridge.
// The build names this file in bridge/agent-manifest.json. When another site's assistant
// calls this site's network, the bridge loads it in a hidden frame on this site's origin,
// which has no page. Only the names in the manifest's "actions.agentTools" reach a
// partner's agents, and only for the agents that list them.
//
// Every read here returns public data only: team names, recent squads with ratings, the
// optimiser's pick, the calibrated forecast, the model's published track record and the
// public XI log. Nothing belongs to one visitor, so each read is shared with every site.
// This site shares no write: publishing an XI stays on its own page, where the visitor
// confirms it.
import { sharedReads } from "../shared-actions.js";

/**
 * Shares this site's public reads with the agent sites that call its network.
 */
class BridgeActions {
  /**
   * Every site on the web. Used only for reads of public data, never for a write.
   */
  static EVERY_SITE = ["*"];

  /**
   * Register the shared reads.
   *
   * :param actions: The runtime registry facade with a register(definition) method.
   */
  static registerActions(actions) {
    const shared = sharedReads({ availability: "bridge", callerOrigins: BridgeActions.EVERY_SITE });
    actions.register(shared.listTeams);
    actions.register(shared.getSquad);
    actions.register(shared.forecastMatch);
    actions.register(shared.suggestXI);
    actions.register(shared.getModelRecord);
    actions.register(shared.getPublicLog);
  }
}

// The bridge calls the module's registerActions export.
export const registerActions = BridgeActions.registerActions;
