# Submission checklist: Open Agentic Web Challenge

For you, the entrant. Each line maps to a rule from the challenge rules excerpt, with an honest status.

- **Done**: finished in the repository.
- **Owner must do**: needs you (an account, a recording, a form, a decision).
- **Check**: probably fine, but confirm before you submit.

Deadline: submissions close **11 Jan 2027, 08:00 PT**. Judging runs until **18 Jan 2027**, and the site must stay up and free to use until then.

**Placeholders in this file:**

| Placeholder | Replace with |
|---|---|
| `https://<space-url>/` | The public Hugging Face Space URL |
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
| 1.3 | Links file | `agentic/links.json` (no peers bound) | Done |
| 1.4 | Well-known files | `agentic/.well-known/nsdeploy.json`, `agentic/.well-known/nsdeploy-agent.json`, plus `agentic/agent-mcp.json` | Done |
| 1.5 | Browser runtime, with its licence | `agentic/runtime/` and `agentic/runtime/LICENSE.txt` (Apache-2.0) | Done |
| 1.6 | Action bridge | `agentic/bridge/action-bridge.html`, `agentic/bridge/agent-manifest.json` | Done |
| 1.7 | Site actions, with an irreversible action that asks the visitor first | `agentic/site-actions.js` (`publish_xi` is `irreversible`); dialog in `agentic/site.js` | Done |
| 1.8 | Bring-your-own-key model settings | Runtime's "AI model settings" panel; manifest `direct_byok: true` | Done |
| 1.9 | Stage 1 conformance check passes locally | Reported passing locally against the official `conformance/check_site.mjs` | Done (local). Re-run on the live URL, see 1.10 |
| 1.10 | Stage 1 conformance check passes on the **live** URL | See the command below | **Owner must do**, after deploy |
| 1.11 | Compare 1.1 to 1.8 with the official Stage 1 file list on the rules page | Rules page | **Check**. This list comes from the repository, not from the full rules text |

Run the conformance check on the live site, from a clone of the open agentic web repository:

```shell
git clone https://github.com/cognizant-ai-labs/agentic-web
cd agentic-web
node conformance/check_site.mjs https://<space-url>/

# optional: also run the model-backed checks on a hosted Otari key
CONFORMANCE_OTARI_API_KEY=<your key> node conformance/check_site.mjs https://<space-url>/
```

Type the key in your own terminal. Do not paste it into a chat, a commit or a screenshot. Save the output; if it fails, fix and re-run before the deadline.

## 2. Deployment and public access

| # | Item | Status |
|---|---|---|
| 2.1 | One Hugging Face Docker Space: agent site at `/`, API at `/api`, React app at `/app/` | **Owner must do** (log in to Hugging Face in your own terminal; approve the deploy) |
| 2.2 | The roughly 230 MB of trained model files under `data/` are in the image. They are not in Git and there is no DVC remote (`docs/DEPLOYMENT.md`) | **Owner must do**, part of 2.1 |
| 2.3 | `agentic/config.js` points at the deployed API. Today it says `http://127.0.0.1:8000`; on the Space it must be the same-origin `/api` (or the full `https://<space-url>/api`) | **Owner must do**, part of 2.1 |
| 2.4 | Production settings from `docs/DEPLOYMENT.md`: `ENABLE_DOCS=false`, `RATE_LIMIT_PER_MINUTE` above 0 (e.g. 60), `CORS_ORIGINS` empty for same-origin, never `*`; `data/published` writable | **Owner must do**, part of 2.1 |
| 2.5 | `/api/health` and `/api/ready` return 200 on the live URL, and `/ready` lists T20 men under `simulation_available_for` | **Owner must do**, after deploy |
| 2.6 | Run the three judge prompts from `DEVPOST.md` on the live site with a free key, end to end | **Owner must do**, after deploy |
| 2.7 | Free, unrestricted testing for judges: no sign-in, no paywall, the Space is public | **Check** after deploy. The site needs no sign-in; judges bring their own model key, and free-tier providers are listed |
| 2.8 | Site stays live until 18 Jan 2027 | **Owner must do**. Check the Space's sleep and hardware settings so it does not sleep or get paused during judging, and open it every few days. Do not change the deployed version after the deadline unless the rules allow it |
| 2.9 | `/publish` decision. `docs/SECURITY.md` (item 13) and the README say this unauthenticated public write endpoint should get auth or a CAPTCHA before a public deploy. It is rate-limited, body-limited and capped at 5,000 entries | **Owner must do**: accept the risk for the judging period (the judge instructions already say anyone can post) or add protection before deploying |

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

## 5. Demo video

| # | Item | Status |
|---|---|---|
| 5.1 | Script under 2 minutes, showing the project running in a browser | Done: `VIDEO_SCRIPT.md` (target 1:45) |
| 5.2 | Record it, with you explaining in your own voice | **Owner must do** |
| 5.3 | No third-party trademarks or copyrighted music without permission; no visible API key | **Owner must do** (tips in `VIDEO_SCRIPT.md`) |
| 5.4 | Final cut is under 2:00 | **Owner must do** |
| 5.5 | Upload to YouTube as **Public**; paste the link into Devpost and `DEVPOST.md` | **Owner must do** |

## 6. Screenshots

| # | Item | Status |
|---|---|---|
| 6.1 | List of screenshots with filenames, states and captions | Done: `SCREENSHOTS.md` |
| 6.2 | Capture them from the live site into `docs/submission/screenshots/` | **Owner must do** (or the capture step), after deploy |
| 6.3 | Upload them to Devpost with their captions, in order | **Owner must do** |

## 7. Judging criteria (Stage 2), where the materials address each

All four are weighted equally. Judges may judge from the text, video and images alone, so each point should be visible there, not only on the live site.

| Criterion | Where it is covered |
|---|---|
| Technological Implementation | `DEVPOST.md` "How we built it" and "How it uses the open agentic web spec"; video shots 2, 3, 5 and 7 |
| Design | `DEVPOST.md` "What it does"; screenshots 1 to 5; video shots 1 to 5 |
| Potential Impact | `DEVPOST.md` "Inspiration", "What it does" and "What's next". The repository's evaluation docs are public. Note: no repository licence file exists yet, so others cannot formally reuse the code; see 8.2 |
| Quality of the Idea | `DEVPOST.md` "Inspiration" and "Challenges" (selection as a tested argument; firm calls instead of an inflated headline) |

## 8. Before you press submit

| # | Item | Status |
|---|---|---|
| 8.1 | Every number in `DEVPOST.md`, the video and the captions matches `docs/MODEL_EVALUATION.md` and the live Results page | **Check** |
| 8.2 | Decide on a licence for the repository (there is no `LICENSE` file today) if you want the "shared with the community" part of Potential Impact to count | **Owner must do** (your choice) |
| 8.3 | Repository is public: https://github.com/WrittenByAli/xi-lab | Done (public on GitHub as of 2026-12-27) |
| 8.4 | `agentic/site.js` still has a `TODO` comment from the template near its top. Harmless, but judges may read the code | **Check** (optional tidy-up) |
| 8.5 | No API keys or secrets in the repository, screenshots or video | **Check** |
| 8.6 | The challenge and the spec are named factually only. No other company names or logos are used as if they endorse the project | Done in these files; **Check** your Devpost text and video |
| 8.7 | Submit on Devpost before 11 Jan 2027, 08:00 PT. Leave a day of margin | **Owner must do** |
