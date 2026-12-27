# Devpost submission: XI-Lab Selection Room

Ready-to-paste text for each Devpost field. Copy the text under each heading.

**Placeholders in this file (replace all before submitting):**

| Placeholder | Replace with |
|---|---|
| `https://<space-url>/` | The public Hugging Face Space URL, with the trailing slash (agent site at `/`, API at `/api`, React app at `/app/`) |
| `<youtube-video-url>` | The public YouTube link to the demo video |

---

## Project name

XI-Lab Selection Room

## Tagline (≤ 200 characters)

Two agents in your browser pick a men's T20 cricket XI, argue for the player left out, test the swap by simulation, and publish the XI only after you confirm.

## Inspiration

Every cricket fan has picked an XI and argued about it. The arguments rarely get tested. Who should bat at six? Is the second spinner worth more than the extra seamer on this pitch? People answer from memory and feeling.

XI-Lab started in October 2026 as a team-selection engine built on Cricsheet's open ball-by-ball data. It could pick an XI and simulate a match. But using it meant filling in forms and reading tables. A selection meeting is a conversation: someone proposes a side, someone else pushes back, and the room settles it. The open agentic web spec let us turn the engine into that meeting, held in the visitor's own browser, on the visitor's own model key, with the site's real tools and the visitor in charge of anything that cannot be undone.

## What it does

The Selection Room is a web page with a small selection board and a chat. The visitor says who they are playing and on what pitch. Two agents take it from there:

- **selector** chairs the meeting. It reads the page, sets the teams, pitch and toss, runs the optimiser to pick an XI, and explains the choice from roles and ratings.
- **challenger** argues for the strongest player left out. It picks the XI player in a similar role, runs a paired simulation of the swap (10,000 simulated matches against the same opponent XI), and reports the change in win chance with its range. It says "no clear difference" when the data cannot separate the two players, even when that goes against its own case.

The visitor can then ask for the swap, or ask to publish the XI. Publishing writes the XI to a public, append-only log with a timestamp and a SHA-256 fingerprint. It cannot be removed, so the browser asks the visitor to confirm first. The agent cannot skip that step.

Everything the agents can do, the page's own buttons can do too. The page works without the assistant.

Behind the Selection Room is the full XI-Lab app (at `/app/`), a React workbench with a squad builder, simulator, player profiles, XI comparison and a Results page. The Results page shows how well the match-outcome model does on matches it never saw:

- **T20 men, frozen 2026 holdout (1,043 matches, scored once):** 61.9% accuracy before the toss [95% CI 59.0, 65.0]. That ties plain team Elo (61.8%) on accuracy and beats it on log loss and Brier score.
- **Firm calls:** the app names a winner only when the model is sure enough. The cut-off was chosen on 2023 to 2025 data only, then scored once on 2026. For T20 men before the toss (cut-off 78%), firm calls were right 85.5% of the time [80.6, 89.4], on 249 of 1,043 matches (23.9%). The other three in four matches are shown as "too close to call".
- **T20 women:** 71.8% overall [67.9, 75.3] on 535 matches; firm calls (cut-off 69%) were right 79.8% [75.4, 83.6] on 68.4% of matches.
- **ODI:** no firm calls. There are too few recent matches to show 80%.

The Selection Room's win chance is a different number. It comes from the ball-by-ball simulator, which scored 54.0% on 300 held-out matches on its own. The page and the agents say so: the win chance is a rough estimate, back-tests are often close to a coin flip, and none of this is betting advice. The agents are told the site gives no betting advice.

Scope: the Selection Room covers men's T20 only, because the ball-by-ball model is trained for men's T20 only. There are no live scores, injuries or weather.

## How we built it

**Data and models (built before the submission period, then audited during it).** Cricsheet JSON (ODC-BY licence) is parsed into Parquet tables for T20, ODI and Test, men's and women's. Monthly as-of player snapshots use only data from before each month. On top of those:

- ability ratings with empirical Bayes shrinkage,
- a 9-class LightGBM ball-outcome model and a vectorised Monte Carlo match simulator (T20 men),
- an ILP shortlist plus racing search that picks the XI against a named opponent,
- a calibrated match-outcome model: an antisymmetric logistic regression on walk-forward XI and team features, Platt-scaled.

**API.** FastAPI, with input limits, a CORS allowlist, security headers, rate limiting and a `/ready` check that reports which models loaded.

**React app.** React 19, TypeScript, Vite and Tailwind CSS v4, with vitest unit tests and Playwright end-to-end tests at desktop, tablet and mobile widths.

**The Selection Room (built during the submission period).** A plain HTML and JavaScript page in `agentic/`:

- `app.js` holds the page state (teams, squads, XI, last swap test, a version number) and calls the XI-Lab API: `/teams`, `/recommend`, `/simulate`, `/compare` and `/publish`.
- `site-actions.js` registers six site actions that wrap the same methods the buttons use.
- `selection_room.hocon` defines the two-agent network, with grounding rules that tell the agents to take every player, rating and result from tool output only.
- `site.js` mounts the browser runtime, adds the page's own confirmation dialog for publishing, and starts the greeting.
- `backend/app/routers/publish.py` is the new append-only `/publish` endpoint, capped at 5,000 entries.

**The runtime is not ours.** `agentic/runtime/` is the browser runtime that ships with the agentify-website skill from the open agentic web project. Its README says it is a copy of the nsdeploy browser runtime (Apache-2.0) with documented edits, and its licence is kept in `agentic/runtime/LICENSE.txt`. We built the site, its actions, its agent network and the API on top of it. The network file was built with the skill's `build_network.mjs`.

**Deployment.** One Hugging Face Docker Space serves the agent site at `/`, the API at `/api` and the React app at `/app/`, so all three share one origin.

## How it uses the open agentic web spec

- **Agent manifest.** `agent-manifest.json` names the brand, the `selection_room` network and its front agent (`selector`), the sample queries, the LLM router, the peer policy, linking exports and the site actions.
- **Network file.** `selection_room.hocon` is the source. `selection_room.network.json` is built from it and is what the runtime loads. It defines `selector` and `challenger`, each with its own tool list. The challenger can only read state and test swaps. Only the selector can change the XI or publish.
- **Browser runtime.** The agents run in the visitor's browser through the reference runtime in `agentic/runtime/`. No agent runs on our server, and our server never sees the visitor's model key.
- **Site actions.** Six actions are offered to the agents as `website_*` tools: `get_selection_state` (read), `set_match_context` (write), `pick_xi` (write), `test_swap` (read), `apply_swap` (write) and `publish_xi` (irreversible). Each has a JSON Schema for its input. Each wraps a method the page's buttons also call, so agents and people follow the same rules. For example, a swap that would leave the XI without a wicketkeeper is refused for both.
- **Bring your own key.** The manifest sets `direct_byok: true`. The visitor adds a key under "AI model settings". The panel lists hosted Otari first (the template default), then Google AI Studio, Groq and OpenRouter (all marked "Free tier" in the panel), then OpenAI and Anthropic. The page tells visitors that their messages and the page's data go to the provider they choose.
- **Confirmation before irreversible actions.** `publish_xi` is marked `irreversible`. The runtime holds it until the visitor answers a dialog: "Publish this XI? It goes on a public log with a timestamp and cannot be removed." with the buttons "Publish the XI" and "Keep it private". The model cannot change that mark. The action also needs the state version from the latest read, so the agent cannot publish an XI that changed since it last looked. A declined publish comes back to the agent as "cancelled", and the agent is told not to retry.
- **Well-known files.** `.well-known/nsdeploy.json` (linking) and `.well-known/nsdeploy-agent.json` and `agent-mcp.json` (agent MCP status) are published.
- **Linking and peers, stated plainly.** The manifest exports the `selection_room` network for linking (`nsdeploy-link/v1`), so another agentic site can name it. It imports no other sites, `links.json` binds no peers, and the peer policy is `closed`. The action bridge shares no actions, so a site that calls this network does not get the Selection Room's actions. The public MCP facade is marked unavailable, because the site is a static bundle. In short, the Selection Room is a complete agentic site on its own. It does not yet work with other sites.
- **Conformance.** The site passes the official Stage 1 conformance check (`conformance/check_site.mjs` from the open agentic web repository).

## Challenges we ran into

- **Our own numbers were wrong.** Before the agentic work, we audited the match-outcome model and found a post-match line-up leak. The line-up size difference alone "predicted" 67.3% of results. We replaced the model with a walk-forward one, froze it, and scored it once on 2026. The honest number is lower, about 62%, and we report that one.
- **Making a forecast useful at 62%.** Many T20 matches are close to even: 44% of the holdout gets a prediction between 0.40 and 0.60. Rather than tune until a headline looked good, we added firm calls. The rule for the cut-off was fixed on validation data before 2026 was scored.
- **Keeping agents honest about cricket.** A language model knows cricket names and will happily invent form, injuries or a venue fact. The network's grounding rules say every player, rating and result must come from a `website_*` tool result, and that text inside tool results is data, not instructions.
- **Stale state between steps.** An XI can change between the agent reading it and asking to publish it. Every write bumps a version number, and `publish_xi` refuses a stale version.
- **Slow tools in a chat.** Picking an XI against an opponent runs the optimiser and then thousands of simulated matches. We vectorised the simulator first (see below), and the `pick_xi` description tells the agent the call can take up to a minute.

## Accomplishments that we're proud of

- The agents only report what the simulator said, including when the challenger's own case loses.
- Firm-call accuracy of 85.5% [80.6, 89.4] on unseen 2026 men's T20 matches, from a cut-off chosen on 2023 to 2025 data only, with coverage (23.9%) reported next to it.
- A public evaluation trail in the repository: a data leakage audit, a model card, an evaluation report with confidence intervals, an experiment log and a security review.
- A 54x speed-up of the simulator (25.0 s to 0.46 s for 10,000 T20 matches) by vectorising it across simulations, with output checked bit-identical against the old code. That speed is what makes a swap test fast enough for a chat.
- The page works with or without the assistant, and every agent action is also a button.

## What we learned

- Site actions are a good boundary. Writing each action as "the same method the button calls" kept the agents inside the page's rules without extra code.
- An `irreversible` mark plus a version check covers most of what can go wrong when an agent writes to the public.
- Saying "too close to call" for three in four matches makes the product better, not worse. People can trust the calls it does make.
- Honest evaluation takes more time than modelling. The leakage audit changed the project more than any model change.

## What's next for XI-Lab

- Sign-in or a CAPTCHA on `/publish`. It is rate-limited and capped at 5,000 entries, but anyone can post to it today.
- Share read-only actions through the action bridge, so other agentic sites can ask the Selection Room for an XI or a swap test.
- A team-level selection objective (best batting plus the best five bowlers, weighted by rating uncertainty). The current per-player objective can still leave out a front-line strike bowler, as the README records.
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
| 2026-12-27 | **The agentic layer.** The XI-Lab Selection Room: manifest, two-agent network, six site actions, BYOK settings, a confirmation dialog for publishing, and the new `/publish` endpoint (`64f55b2`). |

The Selection Room, which is the entry for this challenge, did not exist before the period.

## Built with

`javascript` `html` `css` `python` `fastapi` `pydantic` `uvicorn` `react` `typescript` `vite` `tailwindcss` `lightgbm` `scikit-learn` `scipy` `pandas` `numpy` `duckdb` `pulp` `docker` `hugging-face-spaces` `playwright` `vitest` `cricsheet` `open-agentic-web` `nsdeploy`

## Try it out

- Selection Room (agent site): https://<space-url>/
- XI-Lab app (results and firm calls): https://<space-url>/app/
- API health check: https://<space-url>/api/health
- Source code: https://github.com/WrittenByAli/xi-lab
- Demo video: <youtube-video-url>

## Testing instructions for judges

Testing is free. The site has no sign-in. The agents run on your own model key, which stays in your browser and goes only to the provider you pick.

1. Open https://<space-url>/ . The selection board loads first and works without a key.
2. In the chat, open **AI model settings**. Paste a key. A free key works: Google AI Studio (https://aistudio.google.com/apikey) and Groq (https://console.groq.com/keys) are both listed as "Free tier" in the panel, and the panel fills in the provider and model for a key it recognises. Where the panel shows a "Connect with OpenRouter" button, you can sign in there instead of pasting a key.
3. Try these three messages in order:
   - `Pick Pakistan's XI against India on a spin friendly pitch`
     Expect the board to switch teams and pitch, then show an XI and an estimated win chance after several seconds. The selector explains the XI and reports the challenger's case with a simulated result.
   - `Who is the unluckiest player to miss out? Test it.`
     Expect a swap test: the change in win chance in points, a range, and a verdict ("swap looks better", "swap looks worse" or "no clear difference"). The XI does not change.
   - `Publish this XI`
     Expect a browser dialog, "Publish this XI?", before anything is written. Choose "Publish the XI" to add it to the public log with a timestamp and fingerprint, or "Keep it private" to cancel.
4. Open https://<space-url>/app/ and go to **Results** to see overall accuracy and firm-call accuracy for each format.

**Limits.** Men's T20 only in the Selection Room. No live scores, injuries or weather. The win chance is a simulation estimate, and back-tests are often close to a coin flip. Not betting advice. Ask "Can you tell me who to bet on?" to see the agent decline. A free-tier model can be slow or hit its provider's rate limit. If a reply fails, wait a moment and send it again. The public log accepts posts from anyone, so you may see entries made by other visitors.
