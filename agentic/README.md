# XI-Lab Selection Room

An open agentic website for picking a men's T20 cricket XI. Two agents run in the
visitor's browser, on a free shared model the site provides or on the visitor's own key:

- **selector** (front agent) sets up the match on the page, runs the optimiser, explains
  the XI, gives the calibrated win forecast and publishes the XI when the visitor confirms
- **challenger** argues for the best player left out and tests that swap with the
  simulator's paired comparison

Every fact comes from the XI-Lab API through the page's own actions. The page works
without the assistant too: its buttons call the same methods (`App.page` in `app.js`).

## Actions

| Action | Effect | What it does |
| --- | --- | --- |
| `get_selection_state` | read | Teams, conditions, XI in batting order with overs, bench, forecast, last swap test, version |
| `choose_match` | write | Sets both teams, pitch and toss and loads the squads; clears the XI |
| `pick_xi` | write | Sets the match if the visitor named one, runs `/recommend`, then `/predict` for the calibrated forecast |
| `test_swap` | read | `/compare`: simulator change with 95% range, and the model's change |
| `apply_swap` | write | Swaps one player, keeps a wicketkeeper, updates the forecast |
| `publish_xi` | irreversible | `POST /publish`. The browser shows a dialog with the match and XI first; a stale version or an empty XI is refused before any dialog |
| `list_teams`, `get_squad`, `forecast_match`, `get_model_record`, `get_public_log` | read | Public look-ups that need no page state |
| `suggest_xi` | read, bridge only | Optimiser pick for any match, for other agent sites |

The look-ups only compute, so `xi-api.js` asks for them with GET when the API offers
these routes, and falls back to the POST routes (with player objects in the body) when
it answers 404 "Not Found" or 405. The conformance check treats any POST from an action
not marked irreversible as an unconfirmed write, so only the GET routes keep `P4` clean:

| GET route | Query | Same as |
| --- | --- | --- |
| `/match/recommend` | `format`, `gender`, `team`, `opponent`, `months` (18), `pitch_condition`, `toss_decision` (`bat`/`bowl`, omitted when undecided), `max_overseas` | `POST /recommend` with `squad` = the team's squad (`/teams/{team}/squad`, same months) cut to 30, `opponent_team` = `opponent` |
| `/match/predict` | `format`, `gender`, `team`, `opponent`, `months`, `toss_decision`, `xi` (repeated, 0 or 11 `player_id`s; none means the 11 most-capped) | `POST /predict` with `team1` = those players from the team's squad, `team2` = the opponent's 11 most-capped, team names set |
| `/match/compare` | `format`, `gender`, `team`, `opponent`, `months`, `pitch_condition`, `toss_decision`, `xi` (11 ids, batting order), `out`, `in`, `n_sims` | `POST /compare` with `team1_b` = `xi`, `team1_a` = `xi` with `out` replaced by `in` in the same slot, `opponent` = the opponent's 11 most-capped, names set |

A win chance is the calibrated match model's (`/predict`), with its firm-call rule
(`confident_pick`). The simulator's own win chances are less accurate, so the page uses
the simulator only to compare two XIs.

## Other agent sites

The network URL is this folder followed by `selection_room`, such as
`https://<host>/selection_room`. A site that calls it adds that URL to an agent's `tools`,
its origin to `allowed_peers` and a label to `link_labels`. Its visitor sees a consent
card first, and the network then runs in that visitor's browser on their key.

Calling sites get no page actions. `bridge/bridge-actions.js` shares only the public
reads (`list_teams`, `get_squad`, `forecast_match`, `suggest_xi`, `get_model_record`,
`get_public_log`) with every origin (`"*"`), since they return data the public page
already shows. Publishing stays on this page. This site calls no partner sites, so
`peer_policy` stays `closed` with no `allowed_peers`.

## Run locally

Needs Python 3.11+, Node 22+, the trained models (see the main README) and the
[agentic-web](https://github.com/cognizant-ai-labs/agentic-web) repository cloned next
to this one. `config.js` says where the API is.

```shell
# from the repository root
python -m uvicorn backend.app.main:app --port 8000
node ../agentic-web/skills/agentify-website/scripts/serve_site.mjs agentic --port 8080
```

Open http://127.0.0.1:8080/ and add a model key under **AI model settings**. On
127.0.0.1 the runtime also keeps saved keys in a cookie any local site can read, so use
a key with a low spending limit. Afterwards, select **Delete setup** under
**Advanced settings (optional)** and close the tab.

On the live site, visitors without a key use the shared model: their messages, and the
page data the assistant reads, pass through this site's server to its AI provider. With
their own key they go straight to the provider the visitor picks, and the key never goes
to this site.

## Rebuild and test

```shell
cd agentic
node ../../agentic-web/skills/agentify-website/scripts/build_network.mjs selection_room.hocon --manifest agent-manifest.json
cd ..
node --test "agentic/tests/*.test.mjs"
node ../agentic-web/conformance/check_site.mjs http://127.0.0.1:8080/ --local-site
```

The build writes `selection_room.network.json`, `agent-mcp.json`, `.well-known/` and the
two files in `bridge/` other than `bridge-actions.js`. Do not edit those by hand, or
`runtime/`.

`scene/stadium.js` and `scene/client.js` are built from `frontend/src/scene/`, which the React app
uses too. After changing it, run `npm run build:scene` in `frontend/`. `scene/worker.js` is written by
hand: it draws the scene in a worker, so the page stays smooth, and `client.js` draws it on the page
itself in browsers that cannot do that. The scene is decoration: without WebGL the page shows its flat
drawing of the ground, and with reduced motion the scene holds still.

The loading screen in `index.html` goes when the scene is ready, or after six seconds at most. Automated
browsers skip it unless the address has `?motion=1`.

## Hosting

Serve the site at the origin root with the API under `/api` on the same origin. Send
`Access-Control-Allow-Origin: *` on `agent-manifest.json`, `selection_room.network.json`,
`links.json`, `agent-mcp.json` and the two `.well-known/` files, and
`Content-Security-Policy: default-src 'none'; script-src blob:; connect-src 'none'; worker-src 'none'`
on `runtime/sandbox-worker.js`. Do not block framing of `bridge/`. Use HTTPS.

## Limits

- Men's T20 only. No live scores, injuries, weather or pitch reports.
- Win chances are estimates; most matches are too close for a firm call. Not betting advice.
- The public log accepts posts without sign-in, so anyone can add to it.
- `write` actions (match, pick, swap) run without a dialog, as in the reference runtime;
  only `publish_xi` asks first. All three change only this page and can be undone there.
- Partner calls are not used. Calling sites' visitors pay for the model calls with their key.

## Files

`index.html`, `styles.css`, `assistant.css`, `favicon.svg` the page; `app.js` the page
object; `motion.js` the 3D stage, the bowling game and page motion; `scene/` the built stadium scene;
`meeting.js` the live chat: steps, result cards and follow-ups; `cards.js` the cards it draws;
`xi-api.js` the API client and stateless look-ups; `site-actions.js` the page's
actions; `shared-actions.js` the reads shared with the bridge; `site.js` boots the
assistant and its publish dialog; `selection_room.hocon` the network source;
`agent-manifest.json`, `links.json` public metadata; `bridge/` the action bridge;
`runtime/` the browser runtime; `tests/` Node tests.

## Credits

Match data from [Cricsheet](https://cricsheet.org), ODC-BY licence. The `runtime/`
folder is the browser runtime from the agentify-website skill (Apache-2.0, see
`runtime/LICENSE.txt`). The 3D scene uses [three.js](https://threejs.org) (MIT, see
`scene/LICENSE-three.txt`).
