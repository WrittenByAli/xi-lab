# Devpost submission: XI-Lab Selection Room

Ready-to-paste text for each Devpost field. Copy the text under each heading.

**Placeholders in this file (replace all before submitting):**

| Placeholder | Replace with |
|---|---|
| `https://xi-lab-production-511621e9.up.railway.app/` | Filled in: the Railway URL, with the trailing slash (agent site at `/`, API at `/api`, React app at `/app/`) |
| `<youtube-video-url>` | The public YouTube link to the demo video |

---

## Project name

XI-Lab Selection Room

## Tagline (≤ 200 characters)

Agents in your browser pick a men's T20 cricket XI, argue for the player left out, test the swap by simulation, give a calibrated forecast, and publish only after you confirm.

## Inspiration

Every cricket fan has picked an XI and argued about it. The arguments rarely get tested. Who should bat at six? Is the second spinner worth more than the extra seamer on this pitch? People answer from memory and feeling.

XI-Lab started in October 2026 as a team-selection engine built on Cricsheet's open ball-by-ball data. It could pick an XI and simulate a match. But using it meant filling in forms and reading tables. A selection meeting is a conversation: someone proposes a side, someone else pushes back, and the room settles it. The open agentic web spec let us turn the engine into that meeting, held in the visitor's own browser, with no key or sign-up needed, with the site's real tools and the visitor in charge of anything that cannot be undone.

## What it does

The Selection Room is one web page. At the top is the match: both teams, the pitch and the toss. Below it is the board: the XI in batting order with roles, ratings and overs, a calibrated win forecast, a swap tester and the public log. Below that is the selection meeting, a chat with two agents:

- **selector** chairs the meeting. It reads the page, sets the match, runs the optimiser to pick an XI, explains the pick, gives the forecast, and publishes the XI when the visitor asks and confirms.
- **challenger** argues for the strongest player left out. It picks the XI player in a similar role, tests the swap with a paired simulation (10,000 simulated matches for each XI against the same opponent), and reports the change in win chance with its 95% range and the match model's change. It says "no clear difference" when the range crosses zero, even when that loses its own case.

**The forecast is the calibrated match model, not the simulator.** The board shows both teams' win chances on a meter, with a badge: "Firm call: Pakistan", for example, or "Too close to call". The model names a winner only when one side reaches its cut-off. The simulator is used only to compare two XIs, because on its own it is less accurate (61.8% on 2,105 matches from 2024 and 2025).

How well the match model does on 2026 matches it never trained on (also on the app's Results page):

- **Firm calls, T20 men:** right 81.0% of the time [95% CI 76.9, 84.6]. The cut-off (70%, before the toss) was chosen on 2023 to 2025 data only. It made a call in 395 of 1,043 matches (37.9%); the rest are "too close to call".
- **T20 women:** 72.1% accuracy across every match [68.0, 75.9], on 535 matches. Firm calls (cut-off 61%) were right 80.6% [76.4, 84.3], on 71.4% of matches.
- **T20 men, every match (1,043):** 66.8% accuracy before the toss [63.8, 69.5]. Plain team Elo gets 61.8%. Internationals are 74.2%; club matches are 57.7%, and the IPL is near a coin flip.
- **How it was tested:** the model was frozen, then scored once on 2026. An earlier version had been scored on the same matches, so this is a second look at that year, not a fully blind test.
- **For matches to come:** the site now runs the same model refitted on every match to December 2026. That refit has seen 2026, so the scores above stay with the version that had not.
- **ODI:** no firm calls. There are too few recent matches to show 80%.

**The page moves with the meeting.** A 3D stadium sits behind the page and its camera follows the visitor from section to section. In the chat, each step the agents take appears as it happens, and the answers come with cards: the XI on a field, the forecast meter, the swap test with its range and a "Make the swap" button, and one-click follow-ups. For fun, a visitor can bowl an over. With reduced motion the scene holds still, and without WebGL the page shows a flat drawing instead.

**Publishing asks first.** Publishing writes the XI to a public, append-only log with a timestamp and a SHA-256 fingerprint. It cannot be removed. So a dialog first shows the match and the XI, with "Publish the XI" and "Keep it private". This happens whether the visitor presses the page's button or an agent asks. The agent cannot skip it.

**The page works without the assistant.** Every agent action is also a button, and both call the same methods. A Stop button cancels a pick in progress, and nothing on the page changes.

**Other agentic sites can call it.** A section at the bottom gives the network URL. Another site can run the Selection Room's agents in its own visitor's browser and use its public reads: the team list, a team's recent squad, a suggested XI, a forecast, the model's track record and the public log. It never gets the page's write actions, so publishing stays on XI-Lab's page.

Behind the Selection Room is the full XI-Lab app at `/app/`: a React workbench with a squad builder, simulator, player profiles, XI comparison and the Results page.

Scope: the Selection Room covers men's T20 only, because the ball-by-ball model is trained for men's T20 only. There are no live scores, injuries or weather. Nothing here is betting advice, and the agents refuse to give tips, odds or stakes.

## How we built it

**Data and models (built before the submission period, then audited during it).** Cricsheet JSON (ODC-BY licence) is parsed into Parquet tables for T20, ODI and Test, men's and women's. Monthly as-of player snapshots use only data from before each month. On top of those:

- ability ratings with empirical Bayes shrinkage,
- a 9-class LightGBM ball-outcome model and a vectorised Monte Carlo match simulator (T20 men),
- a selector that values an XI as a team, in runs, then tests bench swaps by simulation against a named opponent,
- a calibrated match-outcome model: an antisymmetric logistic regression on walk-forward XI and team features and opposition-adjusted ratings, Platt-scaled, with a firm-call cut-off per format.

**API.** FastAPI, with input limits, a CORS allowlist, security headers, rate limiting and a `/ready` check that reports which models loaded.

**React app.** React 19, TypeScript, Vite and Tailwind CSS v4, with vitest unit tests and Playwright end-to-end tests at desktop, tablet and mobile widths.

**The Selection Room (built during the submission period).** Plain HTML, CSS and JavaScript in `agentic/`:

- `app.js` holds the page state (match, squads, XI, forecast, last swap test, a version number) and the page's buttons.
- `xi-api.js` calls the XI-Lab API: teams, squads, `/recommend`, `/predict`, `/compare`, `/results` and `/publish`. The match look-ups are read-only, so they use GET routes, with the POST routes as a fallback.
- `site-actions.js` registers the page's actions. `shared-actions.js` holds the public reads, used by the page and by the action bridge.
- `selection_room.hocon` defines the two-agent network, with grounding rules: every player, rating, forecast and result must come from a tool result.
- `site.js` mounts the browser runtime, adds the page's own publish dialog, and starts the greeting. `meeting.js` and `cards.js` draw the live steps and result cards.
- `motion.js` runs the 3D stadium, built with three.js from one TypeScript scene that the React app shares.
- `agentic/tests/` has 33 Node tests for the network, the actions, the publish dialog, cancellation, the free-tier limits and the bridge.

**The `/publish` endpoint.** It is append-only, with no update or delete route. It has no login, by design: the site runs in the browser and has no accounts. Instead it is strict. Unknown fields are refused. The team, the opponent and all eleven players must exist in the line-up data, so made-up entries are rejected. It allows 5 posts per IP per minute, 120 new entries per hour in total, and 5,000 entries at most. Writes are atomic. A record stores no IP address or headers. The remaining risk, that anyone can publish a real XI up to those limits, is written down in `docs/SECURITY.md`.

**The runtime is not ours.** `agentic/runtime/` is the browser runtime that ships with the agentify-website skill from the open agentic web project. Its README says it is a copy of the nsdeploy browser runtime (Apache-2.0) with documented edits, and its licence is kept in `agentic/runtime/LICENSE.txt`. We built the site, its actions, its agent network and the API on top of it. The network file was built with the skill's `build_network.mjs`.

**Deployment.** One Docker container on Railway (`deploy/render/Dockerfile`, `backend/app/space.py`) serves the agent site at `/`, the API at `/api` and the React app at `/app/`, all from one origin. The site's config uses `/api` when hosted, so nothing changes at deploy time.

## How it uses the open agentic web spec

- **Agent manifest.** `agent-manifest.json` names the brand, the `selection_room` network and its front agent (`selector`), sample queries, the LLM router, the peer policy, linking exports and the actions.
- **Network file.** `selection_room.hocon` is the source. `selection_room.network.json` is built from it and is what the runtime loads. The selector has the page's actions, the public reads and the challenger. The challenger can only read the page and test swaps.
- **Browser runtime.** The agents run in the visitor's browser through the reference runtime in `agentic/runtime/`. No agent runs on our server, and our server never sees the visitor's model key.
- **Site actions.** The agents get these as `website_*` tools, each with a JSON Schema for its input:
  - page reads: `get_selection_state`, `test_swap`;
  - page writes: `choose_match`, `pick_xi`, `apply_swap`;
  - irreversible: `publish_xi`;
  - public reads that need no page: `list_teams`, `get_squad`, `forecast_match`, `get_model_record`, `get_public_log`, and `suggest_xi` (bridge only).

  Each page action wraps a method the page's buttons also call, so agents and people follow the same rules. A swap that would leave the XI without a wicketkeeper is refused for both.
- **Bring your own key (optional).** The manifest sets `direct_byok: true`. A visitor who prefers their own model adds a key under "AI model settings". The panel offers sign-in with Otari (US or EU) or OpenRouter, or a pasted key; the model and provider URL are under "Advanced settings". The page tells visitors where their messages and the page data the agents read go: through this site's server to its AI provider on the shared model, or straight to the provider they choose on their own key.
- **Confirmation before irreversible actions.** `publish_xi` is marked `irreversible`. The runtime holds it until the visitor answers the page's dialog, which shows the match and the XI. The model cannot change that mark. The action also needs the state version from the latest read, so the agent cannot publish an XI that changed since it last looked, and an empty or stale XI is refused before any dialog opens. A declined publish comes back to the agent as "cancelled", and the agent is told not to retry.
- **Cancellation.** Long tools take the runtime's cancel signal. Stop on the page cancels a pick, and the page stays as it was.
- **Linking and the action bridge.** The manifest exports `selection_room` for linking (`nsdeploy-link/v1`). `bridge/bridge-actions.js` shares the six public reads with any origin, since they return only data the public page already shows. A calling site's visitor sees a consent card first, and the network runs on that visitor's key. No write is shared. The Selection Room calls no other sites itself, so `links.json` binds no peers and the peer policy is `closed`.
- **Well-known files.** `.well-known/nsdeploy.json` and `.well-known/nsdeploy-agent.json` are published, with `agent-mcp.json`. The public MCP facade is marked unavailable, because the site is a static bundle.
- **Conformance.** Run against the live HTTPS site on 2027-01-02, the open agentic web project's `conformance/check_site.mjs` gives `Result: PASS`: 28 checks pass, with no warnings and no failures. One of them sends a real request to the site's shared model.

## Challenges we ran into

- **Our own numbers were wrong.** Before the agentic work, we audited the match-outcome model and found a post-match line-up leak. The line-up size difference alone "predicted" 67.3% of results. We replaced the model with a walk-forward one, froze it, and scored it once on 2026. The honest number was about 62%, and we reported that one. Better ratings later raised it to 66.8%.
- **Making a forecast useful at 67%.** Many T20 matches are close to even: 46% of the 2026 matches get a prediction between 0.40 and 0.60. Rather than tune until a headline looked good, we added firm calls. The cut-off is set on 2023 to 2025 data only.
- **Two win chances.** The simulator and the match model can give different numbers for the same match, and two numbers on one board would be confusing. The match model is the more accurate one, so the board shows only its forecast. The simulator does what it does well: a paired comparison of two XIs.
- **Keeping agents honest about cricket.** A language model knows cricket names and will invent form, injuries or a venue fact. The grounding rules say every player, rating and result must come from a `website_*` tool result, and that text inside tool results is data, not instructions. The public log is written by anyone, so this matters.
- **A public write with no accounts.** We could not add a login to a browser-only site. So `/publish` accepts only real teams and players, and is rate-limited and capped.
- **Stale state between steps.** An XI can change between the agent reading it and asking to publish it. Every write bumps a version number, and `publish_xi` refuses a stale version.
- **Slow tools in a chat.** Picking an XI against an opponent runs the optimiser and the simulator. We vectorised the simulator first (see below), the server remembers picks it has already worked out, and the chat shows each step while it waits.

## Accomplishments that we're proud of

- The agents only report what the tools said, including when the challenger's own case loses.
- Firm calls right 81.0% of the time [76.9, 84.6] on 2026 men's T20 matches the model never trained on, from a cut-off chosen on 2023 to 2025 data only, with coverage (37.9%) reported next to it.
- Overall men's T20 accuracy up from 61.9% to 66.8% on the same 2026 matches, and it holds on competitions it never trained on: 63.9% on 1,500 matches, against 60.4% for team Elo.
- 72.1% accuracy [68.0, 75.9] across every 2026 women's T20 match.
- Other agentic sites can use the Selection Room's reads, while publishing stays on its own page behind a dialog.
- A public evaluation trail in the repository: a data leakage audit, a model card, an evaluation report with confidence intervals, an experiment log and a security review.
- A 54x speed-up of the simulator (25.0 s to 0.46 s for 10,000 T20 matches) by vectorising it across simulations, with output checked bit-identical against the old code. That speed is what makes a swap test fast enough for a chat.
- The page works with or without the assistant, and every agent action is also a button.

## What we learned

- Site actions are a good boundary. Writing each action as "the same method the button calls" kept the agents inside the page's rules without extra code.
- An `irreversible` mark plus a version check covers most of what can go wrong when an agent writes to the public.
- Sharing only reads through the bridge is a simple rule for working with other sites: they get data, never a write.
- Saying "too close to call" for about six in ten men's matches makes the product better, not worse. People can trust the calls it does make.
- Honest evaluation takes more time than modelling. The leakage audit changed the project more than any model change.

## What's next for XI-Lab

- A CAPTCHA or sign-in on `/publish`, if the site gets accounts. Today it is validated, rate-limited and capped, but anyone can post a real XI.
- A persistent store for the public log. On the free host it lives in the container, so a restart clears it.
- Ball-by-ball models for women's T20 and ODI, so the Selection Room can cover them.
- A pipeline re-run as new matches arrive. Ratings are as of the last match in the data (2026-12-21).

## Significant updates during the submission period

XI-Lab existed before the submission period. The first commit was on 2026-10-13, and the last commit before the period was on 2026-11-03. At that point it was a FastAPI backend, a React frontend and trained models. It had no agentic layer.

Everything below was committed after the period opened (11 Nov 2026, 8 pm PT). All dates are from `git log`.

| Date (commit time, UTC+5) | Change |
|---|---|
| 2026-12-27 | **Frontend redesign** as an editorial cricket analytics workbench, with new inputs and controls (`d55401c`, `93efff0`). |
| 2026-12-27 | **ML integrity audit.** Found a post-match line-up leak, replaced the match-outcome model with a walk-forward model, froze it and scored it once on a 2026 holdout (`fa02de5`). Hardened the API, served the calibrated model and fixed XI selection (`0a23f5b`). Added Playwright and vitest coverage and fixed frontend bugs (`7c76564`). Rewrote the README around the audited results (`a2995dd`). |
| 2026-12-27 | **Firm calls.** The app names a winner only above a cut-off chosen on validation data (`888a7b4`). |
| 2026-12-27 | CI fixes (`510a339`, `d98f3d8`). |
| 2026-12-27 | **The agentic layer.** The XI-Lab Selection Room: manifest, two-agent network, site actions, BYOK settings, a confirmation dialog for publishing, and the new `/publish` endpoint (`64f55b2`). |
| 2026-12-27 | **`/publish` hardened**: real teams and players only, strict validation, per-IP and hourly limits, atomic writes (`a2904cb`, `ab2e421`). |
| 2026-12-27 | **One container** for the agent site, API and React app, first packaged as a Hugging Face Docker Space (`0a6bfb5`, `a3f52dd`, `216a0e2`, `aed7b40`). |
| 2026-12-27 | **Selection Room redesign and bridge.** The page headlines the calibrated forecast with firm calls; new public reads; other agent sites can call the network (`e301fb5`, `d9c1fb7`). Node tests (`e799c9b`). Read-only look-ups over GET, and a Stop button that is always shown (`3b78216`). |
| 2026-12-28 | **Selection Room restyle** in the app's dark theme, with motion and a link to the React app (`bfc0cad`). |
| 2026-12-28 | **Runs in 512 MB.** The loaders read only the columns they need, cutting peak memory from about 890 MB to about 470 MB; a lighter search setting for small hosts; a container test in CI at 512 MB and 0.1 CPU. Deployed on Railway (`ef707ed`, `31cc768`). |
| 2026-12-28 | **MIT licence** for the code (`3da368c`). Screenshots retaken on the live site (`0392303`). |
| 2026-12-28 | **Audit fixes**, and the app leads with firm-call and women's T20 accuracy (`26d9fd3`). **Cold-start memory** cut by about 150 MB, to about 400 MB in CI (`1e58bf4`). |
| 2026-12-29 | Screenshots retaken, with the women's overview (`c457762`). |
| 2026-12-29 | **Agents tested with real models.** Run end to end on Groq's free tier, which first failed with rate-limit (429) and request-size (413) errors. The agents now wait out rate limits without spending their time limit, send shorter requests, read errors sent mid-stream, retry a malformed tool call, and quote tool results instead of restating numbers. A CI job runs the 29 agent tests (`8994e2d`). |
| 2026-12-29 | **Shorter replies and readable bowling figures.** The selector sums up a pick instead of reprinting the board, and bowling is shown as economy and balls per wicket averaged (lower is better) instead of a negative rating. |
| 2026-12-29 | **No AI key needed.** The agents run on a shared model through the site's server, so anyone can try them at once; a visitor can still use their own key (`e85e18f`, `9159b9a`). |
| 2026-12-31 | **Better forecasts.** Ratings adjusted for the opposition raised men's T20 accuracy on 2026 matches from 61.9% to 66.8%. |
| 2026-12-31 | **Better simulator and XIs.** The simulator went from 56.0% to 61.8% on 2,105 matches from 2024 and 2025. The selector now values the XI as a team, and matches 7.7 of the 11 players men's international sides really picked, up from 6.3. |
| 2027-01-01 | **Faster, livelier meeting.** Three shared models hand over to each other at a rate limit, picks are cached, and one step sets the match and picks. A 3D stadium on both sites, live agent steps and result cards in the chat. |
| 2027-01-01 | **Models refitted for 2027.** The same frozen T20 recipe, fitted on every match to December 2026. |
| 2027-01-02 | **Fewer refusals at a rate limit.** The server holds the first request of a message for up to 20 seconds instead of refusing it. Percentages round the same way everywhere, and the screenshots show the new design. |

The Selection Room, which is the entry for this challenge, did not exist before the period.

## Built with

`javascript` `html` `css` `python` `fastapi` `pydantic` `uvicorn` `starlette` `react` `typescript` `vite` `tailwindcss` `three.js` `lightgbm` `scikit-learn` `scipy` `pandas` `numpy` `pyarrow` `pulp` `docker` `railway` `playwright` `vitest` `cricsheet` `open-agentic-web` `nsdeploy`

## Try it out

- Selection Room (agent site): https://xi-lab-production-511621e9.up.railway.app/
- XI-Lab app (results and firm calls): https://xi-lab-production-511621e9.up.railway.app/app/
- API health check: https://xi-lab-production-511621e9.up.railway.app/api/health
- Source code: https://github.com/WrittenByAli/xi-lab
- Demo video: <youtube-video-url>

## Testing instructions for judges

Testing is free. The site has no sign-in and needs no AI key: the agents run on a shared free model that the site provides. You can also use your own key, which stays in your browser and goes only to the provider you pick.

1. Open https://xi-lab-production-511621e9.up.railway.app/ .
2. Optional, without the assistant: choose two teams and press **Pick the XI**. The XI appears in batting order, with the forecast meter and a "Firm call" or "Too close to call" badge. Press **Stop** during a pick to cancel it.
3. Nothing to set up: **AI model settings** reads "paid for by this site, no key needed". The shared model is `openai/gpt-oss-120b` on Groq's free tier; when it reaches a limit, `qwen/qwen3.8-27b` or `openai/gpt-oss-20b` takes over. The site allows each visitor about 60 model requests a day, which is 10 or more messages. If it says the allowance is used up, add your own key there: a free Groq key works (https://console.groq.com/keys). Paste it and the panel picks the provider and its default model.
4. Try these messages in order. The buttons in the chat send similar messages with one click.
   - `Pick Pakistan's XI against India on a spin friendly pitch`
     Expect the board to switch the match, then show an XI and the forecast. The selector sums up the side in a few lines and invites you to ask who missed out. The first pick for a match runs the optimiser, and the reply takes about 5 to 20 seconds; a repeat is quicker.
   - `Who is the unluckiest player to miss out? Test the swap.`
     This runs two agents and a 10,000-match simulation, so on a free tier it can take from ten seconds to a minute or so. Expect the challenger's case for the bench player it would bring in, and a swap test: the change in win chance in points, a 95% range, a verdict ("swap looks better", "swap looks worse" or "no clear difference") and the model's change. The XI does not change.
   - `How accurate are your forecasts?`
     Expect the model's held-out record, read from the site.
   - `Publish this XI`
     Expect a dialog, "Publish this XI?", with the match and the eleven names, before anything is written. Choose "Publish the XI" to add it to the public log, or "Keep it private" to cancel.
5. Open https://xi-lab-production-511621e9.up.railway.app/app/results to see overall and firm-call accuracy for each format.

**Limits.** Men's T20 only in the Selection Room. No live scores, injuries or weather. The forecast is an estimate, and most matches are too close to call. Not betting advice: ask "Who should I bet on tonight?" to see the agent decline. A free-tier model has a per-minute limit (Groq's free tier allows 8,000 tokens a minute). When the provider asks the agents to slow down, the chat says so and continues by itself, so a reply can take up to a minute or two. The shared model's per-minute limit covers every visitor at once, so when several people use it together each reply takes longer. One message uses about three to six model requests. The public log accepts posts from anyone, so you may see entries by other visitors, and it is cleared when the service restarts.
