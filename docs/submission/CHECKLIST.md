# Submission checklist: Open Agentic Web Challenge

For you, the entrant. Each line maps to a rule from the challenge rules excerpt, with an honest status.

- **Done**: finished in the repository.
- **Owner must do**: needs you (an account, a recording, a form, a decision).
- **Check**: probably fine, but confirm before you submit.

Deadline: submissions close **11 Jan 2027, 08:00 PT**. Judging runs until **18 Jan 2027**, and the site must stay up and free to use until then.

**Placeholders in this file:**

| Placeholder | Replace with |
|---|---|
| `https://xi-lab-production-511621e9.up.railway.app/` | Filled in: `https://xi-lab-production-511621e9.up.railway.app/` (Railway) |
| `<youtube-video-url>` | The public YouTube link to the demo video |

The same placeholders appear in `DEVPOST.md`, `VIDEO_SCRIPT.md` and `SCREENSHOTS.md`. Replace them everywhere once the URLs exist:

```shell
grep -rn "<space-url>\|<youtube-video-url>" docs/submission/
```

## 1. Stage 1: the agentic site and its files

| # | Item | Where | Status |
|---|---|---|---|
| 1.1 | Agent manifest | `agentic/agent-manifest.json` | Done |
| 1.2 | Network file, built from its HOCON source | `agentic/selection_room.network.json` from `agentic/selection_room.hocon` | Done |
| 1.3 | Links file | `agentic/links.json` (no peers bound; this site calls no other site) | Done |
| 1.4 | Well-known files | `agentic/.well-known/nsdeploy.json`, `agentic/.well-known/nsdeploy-agent.json`, plus `agentic/agent-mcp.json` | Done |
| 1.5 | Browser runtime, with its licence | `agentic/runtime/` and `agentic/runtime/LICENSE.txt` (Apache-2.0) | Done |
| 1.6 | Action bridge, so other agent sites can call the network | `agentic/bridge/`; `bridge-actions.js` shares six public reads (`list_teams`, `get_squad`, `forecast_match`, `suggest_xi`, `get_model_record`, `get_public_log`) with any origin. No write is shared | Done |
| 1.7 | Site actions, with an irreversible action that asks the visitor first | `agentic/site-actions.js` (`publish_xi` is `irreversible`); dialog in `agentic/site.js`. The page's own Publish button opens a dialog too | Done |
| 1.8 | Bring-your-own-key model settings | Runtime's "AI model settings" panel; manifest `direct_byok: true` | Done |
| 1.9 | Conformance check passes locally | `Result: PASS` against the open agentic web project's `conformance/check_site.mjs` with `--local-site`. Expected WARN: S2 (http, not https, on a local run) | Done (local) |
| 1.10 | Conformance check passes on the **live** URL | Run on 2027-01-02 against the live HTTPS URL with the check's version of 2026-12-31: 28 PASS, 0 WARN, 0 FAIL, including one real request to the shared model. `Result: PASS`. A run while the shared model was at its per-minute limit failed, so the server now holds a first request for up to 20 seconds | Done. Re-run after any redeploy |
| 1.11 | P4: read-only look-ups should not look like writes to the check | The site asks for match look-ups with GET when the API has the GET routes, and falls back to POST. The GET routes are merged and deployed | Done: P4 passes on the live URL (2026-12-29). Before, it said: check that the GET routes are merged and deployed before the live run, and that P4 is clean there |
| 1.12 | Node tests for the site | `node --test agentic/tests/selection_room.test.mjs agentic/tests/free_tier.test.mjs` (33 tests) | Done: all 33 pass, and CI runs them ("Selection Room agent tests"). The old failing test was fixed; it was a test fix, not a site bug |
| 1.13 | Compare 1.1 to 1.8 with the official Stage 1 file list on the rules page | Rules page | **Check**. This list comes from the repository, not from the full rules text |

Run the conformance check on the live site, from a clone of the open agentic web repository:

```shell
git clone https://github.com/cognizant-ai-labs/agentic-web
cd agentic-web
node conformance/check_site.mjs https://xi-lab-production-511621e9.up.railway.app/

# optional: also run the real model request on a hosted Otari key
CONFORMANCE_OTARI_API_KEY=<your key> node conformance/check_site.mjs https://xi-lab-production-511621e9.up.railway.app/
```

Type the key in your own terminal. Do not paste it into a chat, a commit or a screenshot. Save the output. If it fails, fix and re-run before the deadline. The check calls the site's actions with made-up values, `publish_xi` included. `/publish` refuses made-up teams and players with a 422, so nothing should reach the log, but look at the log afterwards.

## 2. Deployment and public access

| # | Item | Status |
|---|---|---|
| 2.1 | One Railway service built from `deploy/render/Dockerfile` (variable `RAILWAY_DOCKERFILE_PATH`): agent site at `/`, API at `/api`, React app at `/app/`. Hugging Face now needs PRO for Docker and Gradio Spaces, and Render needs a card | Done: live at https://xi-lab-production-511621e9.up.railway.app/ |
| 2.2 | The trained model files are not in Git. The image downloads them from release `artifacts-v3` and checks their sha256 | Done |
| 2.3 | `agentic/config.js` uses `/api` on the same origin when hosted, and `http://127.0.0.1:8000` only for a local site on port 8080 | Done. Nothing to change at deploy |
| 2.4 | Production settings are set in the Space image: `ENABLE_DOCS=false`, `RATE_LIMIT_PER_MINUTE=60`, `CORS_ORIGINS` empty, `WEB_CONCURRENCY=1`, publish limits `5` per minute per IP, `120` per hour, `5000` entries | Done (Dockerfile). **Check** under the Railway service's Variables that nothing overrides them |
| 2.5 | `/api/health` and `/api/ready` return 200 on the live URL, and `/ready` lists `t20/male` under `simulation_available_for`. `/agent-manifest.json` has `access-control-allow-origin: *` | Done: checked after each deploy |
| 2.6 | Run the judge prompts from `DEVPOST.md` on the live site with a free key, end to end | Done: a pick, a swap test, the record and a declined publish all worked on the live site with the shared model (2027-01-01 and 2027-01-02) |
| 2.7 | Free, unrestricted testing for judges: no sign-in, no paywall, the site is public | Done: checked on 2026-12-28 without signing in. The site needs no sign-in; judges bring their own model key, and free-tier providers are listed |
| 2.8 | Site stays live until 18 Jan 2027. Railway's trial is a one-time $5 credit that expires 30 days after sign-up (about 27 Jan 2027); the service stops if the credit runs out first | **Owner must do**. Watch the credit on Railway's dashboard every few days until 18 Jan. Do not change the deployed version after the deadline unless the rules allow it |
| 2.9 | The public log is stored in the container. A restart, rebuild or wake from sleep clears it | **Owner decision**: accept this for judging (the judge text says so), or attach persistent storage (paid) |
| 2.10 | `/publish` has no login, by design: the site runs in the browser and has no accounts. It accepts only real teams and players from the line-up data, refuses unknown fields, and is limited per IP, per hour and in size. It stores no IP. Remaining risk in `docs/SECURITY.md` (item 13, residual risk 1): anyone can publish real XIs up to the caps | **Owner decision**: accept this for judging, or set `PUBLISH_ENABLED=false` in the Railway service's Variables |
| 2.11 | Judges can try the agents with no key: the shared demo model (`docs/DEPLOYMENT.md`, "Shared demo model"). The judge text in `DEVPOST.md` says no key is needed | Done: the key is set on Railway, and the chat answers on the live site without one (2027-01-02). The free tier allows about 100 requests a day per model, shared by every visitor. **Owner decision**: a paid Groq plan for 11 to 18 Jan removes that risk |

## 3. Text description

| # | Item | Status |
|---|---|---|
| 3.1 | Description of features and functionality | Done: `DEVPOST.md`, "What it does" and "How it uses the open agentic web spec" |
| 3.2 | In English | Done |
| 3.3 | Honest about building on open source and its licences (the runtime is the reference runtime, Apache-2.0; Cricsheet data is ODC-BY) | Done: `DEVPOST.md`, "How we built it" |
| 3.4 | Testing instructions for judges | Done: `DEVPOST.md`, "Testing instructions for judges" |
| 3.5 | Paste each field into the Devpost form | **Owner must do** |
| 3.6 | Replace the placeholders in `DEVPOST.md` | **Owner must do**, after deploy and upload |

## 4. Significant update explanation

| # | Item | Status |
|---|---|---|
| 4.1 | The project existed before the period (first commit 2026-10-13; last commit before the period 2026-11-03). Explain how it was significantly updated during the period | Done: `DEVPOST.md`, "Significant updates during the submission period", dated from `git log` |
| 4.2 | Paste that section into the matching Devpost field (or into the description if there is no separate field) | **Owner must do** |
| 4.3 | Add any commits made after this file was written to that table | **Check** before you submit |

## 5. Demo video

| # | Item | Status |
|---|---|---|
| 5.1 | Script under 2 minutes, showing the project running in a browser | Done: `VIDEO_SCRIPT.md` (film length 1:59) |
| 5.2 | Record the narration in your own voice. The challenge page says the video "must include the Entrant explaining the Project (not AI generated)", so the version with the AI voice does not meet the rules | **Owner must do**: record the 14 lines in `VIDEO_SCRIPT.md` |
| 5.3 | No third-party trademarks or copyrighted music without permission; no visible API key | **Owner must do** (tips in `VIDEO_SCRIPT.md`) |
| 5.4 | Final cut is under 2:00 | **Owner must do** |
| 5.5 | Upload to YouTube as **Public**; paste the link into Devpost and `DEVPOST.md` | **Owner must do** |

## 6. Screenshots

| # | Item | Status |
|---|---|---|
| 6.1 | List of nine screenshots with filenames, states and captions | Done: `SCREENSHOTS.md` |
| 6.2 | Capture them into `docs/submission/screenshots/` with those filenames | Done: captured on 2027-01-02, with the 3D design (shot 7 from a local run of the same code) |
| 6.3 | Check each caption against its image, then upload them to Devpost in order | **Owner must do** |

## 7. Judging criteria (Stage 2), where the materials address each

All four are weighted equally. Judges may judge from the text, video and images alone, so each point should be visible there, not only on the live site.

| Criterion | Where it is covered |
|---|---|
| Technological Implementation | `DEVPOST.md` "How we built it" and "How it uses the open agentic web spec"; video shots 2, 3, 5 and 7; screenshots 3 and 5 |
| Design | `DEVPOST.md` "What it does"; screenshots 1 to 6; video shots 1 to 6 |
| Potential Impact | `DEVPOST.md` "Inspiration", "What it does" and "What's next"; the bridge lets other agent sites use the reads (screenshot 5, video shot 7). The evaluation docs are public, and the code is MIT-licensed |
| Quality of the Idea | `DEVPOST.md` "Inspiration" and "Challenges" (selection as a tested argument; firm calls instead of an inflated headline) |

## 8. Before you press submit

| # | Item | Status |
|---|---|---|
| 8.1 | Every number in `DEVPOST.md`, the video and the captions matches `docs/MODEL_EVALUATION.md` and the live Results page | Done against the docs (66.8%, 81.0% [76.9, 84.6] on 37.9%, T20 women 72.1% and 80.6%, ODI no firm calls, simulator 61.8%). **Check** against the live Results page |
| 8.2 | Licence. The code is under the MIT licence (`LICENSE`). Third-party parts keep their own licences: the browser runtime is Apache-2.0 (`agentic/runtime/LICENSE.txt`) and the Cricsheet match data is ODC-BY | Done |
| 8.3 | Repository is public: https://github.com/WrittenByAli/xi-lab | Done (public on GitHub as of 2026-12-27) |
| 8.4 | `agentic/site.js` had a `TODO` comment from the template near its top | Done: replaced with a plain comment (2026-12-29) |
| 8.5 | No API keys or secrets in the repository, screenshots or video | **Check** |
| 8.6 | The challenge and the spec are named factually only. No other company names or logos are used as if they endorse the project | Done in these files; **Check** your Devpost text and video |
| 8.7 | Submit on Devpost before 11 Jan 2027, 08:00 PT. Leave a day of margin | **Owner must do** |
