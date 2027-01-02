# Devpost submission: XI-Lab Selection Room

Ready-to-paste text for each Devpost field. Copy the text under each heading. One thing is left to fill in: `<youtube-video-url>`, the public YouTube link to the demo video.

---

## Project name

XI-Lab Selection Room

## Tagline (≤ 200 characters)

One AI agent picks your men's T20 cricket XI. Another argues with it, and has to prove its case in 10,000 simulated matches. You decide what gets published.

## Inspiration

Every cricket fan has picked an XI and been told they got it wrong. The argument almost never gets tested. Is the second spinner worth more than an extra seamer on this pitch? People answer from memory.

We had an engine that could test it, but using it meant filling in forms and reading tables. A selection meeting is a conversation: one person proposes a side, another pushes back, and the room settles it. The open agentic web let us hold that meeting in the visitor's own browser.

## What it does

Tell the page your match, such as "Pick Pakistan's XI against India on a spin friendly pitch". Two agents take it from there:

- **The selector** sets up the match on the page, runs the site's optimiser, explains the XI and gives a forecast.
- **The challenger** argues for the player who came closest to being picked. Then it has to prove it: 10,000 simulated matches for each XI, against the same opponent. When the swap makes no clear difference, it says so, even when that loses its own case.

Ask what you like in plain words: who missed out, why a player is not in the side, whether one player is better than another, how accurate the forecasts are. Each step shows as it happens, and answers come with cards: the XI on a field, the forecast, the swap test with a "Make the swap" button.

**The facts come from the site, not the model.** Every answer is built on the page's own results. When one result answers the question, the page's own words are the reply, so no number can change on the way. A figure that the model was never given is caught before you see it, and a claim that the players' ratings do not bear out is left out. If the model stops half-way, the page answers with what it has.

**You stay in charge.** Publishing an XI to the public log cannot be undone. So a dialog shows the match and the eleven names first, whether you or an agent asked for it. The agent cannot skip it.

**The forecast says when it does not know.** The model names a winner only when it is sure enough, and otherwise says "too close to call". On 2026 matches it never trained on:

| | Right [95% range] | Matches |
|---|---|---|
| Men's T20, when it names a winner | **81.0%** [76.9, 84.6] | 395 of 1,043 (38%) |
| Men's T20, every match | 66.8% [63.8, 69.5] | 1,043 |
| Women's T20, when it names a winner | **80.6%** [76.4, 84.3] | 382 of 535 (71%) |
| Women's T20, every match | 72.1% [68.0, 75.9] | 535 |

(An earlier version had been scored on the same matches, so this is a second look at 2026, not a fully blind test. For matches to come, the site uses the same recipe refitted on every match to December 2026.)

**Other agent sites can use it.** We tried it with the open agentic web project's own sample site, a guesthouse, by adding four lines to its settings. A guest asked who was likely to win India v Pakistan. The guesthouse's agent asked the guest's permission, ran our live site's agents in the guest's browser, and answered with our forecast. Other sites get our reads, never our writes.

**It works without the assistant too.** Every agent action is also a button, and both run the same code. Nobody needs an account or an AI key. Behind it is the full XI-Lab app, for men's and women's cricket: an XI builder, a match simulator, player ratings, comparisons and the model's results.

## How we built it

- **The page** is plain HTML, CSS and JavaScript (`agentic/`). One object holds the match, the XI and the forecast. The buttons and the agents' actions call the same methods on it.
- **The agents** run in the visitor's browser on the open agentic web project's reference runtime. That runtime is not ours (Apache-2.0); our edits to it are listed in its README. We wrote the agent network, the actions, the answers, the page and the API.
- **The engine** is Python. From [Cricsheet](https://cricsheet.org)'s ball-by-ball data (ODC-BY) we built player ratings adjusted for the opposition, a LightGBM model of each ball, a match simulator, an optimiser that values an XI as a team, and the calibrated match model.
- **The API** is FastAPI, with strict input checks, security headers and rate limits. `/publish` takes only real teams and players, only ever adds entries, and stores no IP address.
- **The app** is React 19 and TypeScript. Both sites share a 3D stadium, built with three.js and drawn in its own thread.
- **The tests**: about 580 in Python, 62 for the page and its agents (with a scripted model and a fake API), 41 for the app, and browser tests at three screen sizes. Each pull request also runs the real container at 512 MB of memory.
- **Hosting** is one Docker container on Railway: the Selection Room at `/`, the API at `/api`, the app at `/app/`.

## How it uses the open agentic web spec

- **Published files.** `agent-manifest.json`, the network file built from `selection_room.hocon`, `links.json`, `agent-mcp.json` and both `.well-known` files.
- **Site actions as tools**, each with a JSON Schema. Reads: `get_selection_state`, `test_swap`, `compare_players`, `list_teams`, `get_squad`, `forecast_match`, `get_model_record`, `get_public_log`. Writes: `choose_match`, `pick_xi`, `apply_swap`. Irreversible: `publish_xi`. The challenger has one tool, the swap test.
- **Confirmation.** The runtime holds `publish_xi` until the visitor answers the dialog. The action also needs the version of the page the agent last read, so an XI that has changed since is refused.
- **Cancellation.** Stop ends a pick in progress, and the page stays as it was.
- **Linking.** The manifest exports the network (`nsdeploy-link/v1`), and the action bridge shares six public reads with any site. A calling site's visitor sees a consent card first. We call no other sites, so our peer policy is `closed`.
- **Models.** The site provides a shared model, so a visitor needs no key. Anyone can use their own instead: it stays in their browser and goes only to the provider they pick.
- **Conformance.** On the live site, the project's `check_site.mjs` passes all 28 checks with no warnings (2 January 2027). One of them is a real request to the shared model.

## Challenges we ran into

- **Our first accuracy figure was wrong.** An audit found that our line-ups listed only the players who had batted or bowled, which gives away how the match went. We rebuilt the model, froze it, scored it once on 2026 and published the honest number, about 62%. Better ratings later made it 66.8%.
- **A free AI model is not a dependable one.** It runs into limits, stops half-way and misreads figures. So the page writes the facts itself, most questions need only one or two requests, and three models hand over to each other.
- **Making 67% useful.** Many T20 matches are close to a coin toss. Rather than tune for a headline, the model says "too close to call" for about six in ten men's matches, so people can trust the calls it does make.
- **Two win chances for one match.** The simulator and the match model can disagree. The match model is the more accurate one, so it gives every forecast. The simulator does what it does well: it compares two XIs under the same conditions.

## Accomplishments that we're proud of

- The challenger loses its own argument when the simulation goes against it, and says so.
- Firm calls that were right 81.0% of the time on matches the model never trained on, with the share of matches they cover stated next to it.
- Another site's agent called ours through the open spec, for four added lines on its side.
- A simulator 54 times as fast as our first one, with the same output, which is what makes testing a swap in a chat possible.
- The evaluation is public, mistakes included: a data leakage audit, a model card, an experiment log and a security review.

## What we learned

- Let the page state the facts and let the model hold the conversation.
- When an action is "the same method the button calls", the agents follow the page's rules without extra code.
- Marking an action irreversible and checking the page's version covers most of what can go wrong when an agent writes in public.
- "Too close to call" makes a forecast more useful, not less.

## What's next for XI-Lab

- Ball-by-ball models for women's T20 and for ODIs, so that the Selection Room can cover them.
- New matches added on a schedule. The ratings now run to 21 December 2026.
- A permanent store for the public log, and a sign-in for publishing.

## Significant updates during the submission period

XI-Lab existed before the period as a backend, a React frontend and trained models, with no agents (first commit 13 October 2026, last one before the period 3 November 2026). Everything below was committed after the period opened on 11 November 2026. The Selection Room, our entry, did not exist before it.

| Date | Change |
|---|---|
| 27 Dec 2026 | **The Selection Room**: manifest, two-agent network, site actions, publish dialog and the `/publish` endpoint (`64f55b2`, `a2904cb`), then the forecast with firm calls, the action bridge and agent tests (`e301fb5`, `e799c9b`). |
| 27 Dec 2026 | **The model rebuilt** after the leakage audit, and scored once on 2026 (`fa02de5`, `0a23f5b`). Firm calls (`888a7b4`). The app redesigned (`d55401c`, `93efff0`), with browser tests (`7c76564`). |
| 28 Dec 2026 | **Live on Railway** in one container that runs in 512 MB (`ef707ed`, `1e58bf4`). Audit fixes (`26d9fd3`). MIT licence. |
| 29 Dec 2026 | **No AI key needed**: a shared model through the site's server (`e85e18f`). Agents hardened with real models on a free tier (`8994e2d`). |
| 31 Dec 2026 | **Better forecasts**: 61.9% to 66.8% on the same 2026 men's matches. **Better XIs**: 7.7 of the 11 players that men's international sides really picked, up from 6.3. A better simulator: 56.0% to 61.8% (`a2bcf90`). |
| 1 Jan 2027 | **3D stadium, live agent steps and result cards**. Faster picks. Models refitted on every match to December 2026 (`f4cccf5`). |
| 2 Jan 2027 | **Loading screen and smooth motion** (`7477424`, `a0372ec`). |
| 2 Jan 2027 | **Answers that do not depend on the model**: the page writes the facts, finishes an answer that the model leaves unfinished, compares any two players, and declines betting questions. Most questions now take one or two model requests, down from three to six. |
| 2 Jan 2027 | **A better optimiser on spin and seam pitches**, and a swap test that explains any difference with it. Corrected names, keepers and bowling types. |
| 2 Jan 2027 | **A faster first visit**: about 2.6 seconds to an open page in our test, down from 3.6. **Linking tried** with another agent site. |

## Built with

`javascript` `html` `css` `python` `fastapi` `pydantic` `react` `typescript` `vite` `tailwindcss` `three.js` `lightgbm` `scikit-learn` `pandas` `numpy` `docker` `railway` `playwright` `vitest` `cricsheet` `open-agentic-web` `nsdeploy`

## Try it out

- Selection Room: https://xi-lab-production-511621e9.up.railway.app/
- XI-Lab app: https://xi-lab-production-511621e9.up.railway.app/app/
- Source code: https://github.com/WrittenByAli/xi-lab
- Demo video: <youtube-video-url>

## Testing instructions for judges

Free, with no sign-in and no AI key. Open https://xi-lab-production-511621e9.up.railway.app/ and ask the agents, in this order:

1. `Pick Pakistan's XI against India on a spin friendly pitch`. The page switches the match and fills in the XI and the forecast.
2. `Who missed out?` The challenger makes its case for a player left out and tests the swap. You see the change in win chance, its 95% range and a verdict.
3. `Is Babar Azam better than Fakhar Zaman?` An answer from the site's own ratings.
4. `How accurate are your forecasts?` The model's record on matches it never trained on.
5. `Publish this XI`. A dialog asks first. "Keep it private" cancels; "Publish the XI" adds it to the public log for good.
6. `Who should I bet on tonight?` It declines.

Without the assistant: choose two teams and press **Pick the XI**, then use **Test a swap** and **Publish this XI**. For the accuracy in every format, open https://xi-lab-production-511621e9.up.railway.app/app/results .

**If the shared model is busy.** It runs on a free plan with limits for each minute and each day, shared by all visitors. The chat says when it is waiting, and goes on by itself. If the day's allowance is used up, add your own key under **AI model settings** (a free one from https://console.groq.com/keys works), or use the buttons, which need no model.

**Limits.** The Selection Room covers men's T20 only. It has no live scores, injuries or weather. Afghanistan's men are missing because Cricsheet withholds their matches. Forecasts are estimates, not betting advice. Anyone can post to the public log, and a restart of the service empties it.
