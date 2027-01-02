# Submission checklist: Open Agentic Web Challenge

For you, the entrant. Submissions close on **11 January 2027 at 08:00 Pacific time**, which is 9 pm in Pakistan. The site must stay up and free to use until **18 January 2027, 5 pm Pacific time**.

## What is left for you

In this order. The first three take the longest, so start early.

| # | What | How |
|---|---|---|
| 1 | **Record the video's narration in your own voice** | The rules say the video "must include the Entrant explaining the Project (not AI generated)", and the film has an AI voice now. Record the 14 lines in `VIDEO_SCRIPT.md`, run one command, and watch the result once. |
| 2 | **Upload the video to YouTube as Public** | Title, captions and description are in `VIDEO_SCRIPT.md`. Put the link into `DEVPOST.md` in place of `<youtube-video-url>`. |
| 3 | **Fill in the Devpost form** | Paste the text from `DEVPOST.md`, field by field. Upload the eleven pictures in `SCREENSHOTS.md`, in order, with their captions. You can save a draft today and submit later. |
| 4 | Compare the rules page with section "Stage 1 files" below | That list comes from this repository, not from the full rules text. |
| 5 | Decide on the shared AI model for 11 to 18 January | The free Groq plan allows about 100 requests a day for each of our three models, for all visitors together. A message takes one or two. A paid Groq plan removes the risk that a judge finds it used up. No code changes: keep the same key, and raise `DEMO_LLM_PER_DAY` and `DEMO_LLM_VISITOR_PER_DAY` in Railway's Variables if you want more than 600 and 60 a day. |
| 6 | Let three to five cricket fans try it | Ask each for one thing that confused them. Their words are also good evidence of impact for the Devpost text. |
| 7 | Watch the Railway credit every few days until 18 January | It is a one-time $5 credit that runs out 30 days after sign-up, about 27 January. The site stops if it is used up sooner. |
| 8 | On 10 January, check the live site once more | Run the conformance check below, then send the six messages from "Testing instructions for judges" in `DEVPOST.md`. |
| 9 | **Submit**, a day early if you can | Devpost lets you edit the entry until the deadline. Do not change the deployed version after it unless the rules allow that. |

Two things work as designed, but you should know them before judging. Say no to either, and it is a setting:

- **The public log is emptied when the service restarts.** The text for judges says so. Keeping it needs paid storage on Railway.
- **Anyone can publish an XI**, since the site has no accounts. Only real teams and players are accepted, with limits per visitor, per hour and in total. To switch it off, set `PUBLISH_ENABLED=false` in Railway's Variables (`docs/SECURITY.md`, item 13).

## What is done

### Stage 1 files

| Item | Where |
|---|---|
| Agent manifest | `agentic/agent-manifest.json` |
| Agent network, and the source it is built from | `agentic/selection_room.network.json`, `agentic/selection_room.hocon` |
| Links file (this site calls no other site) | `agentic/links.json` |
| Well-known files | `agentic/.well-known/nsdeploy.json`, `agentic/.well-known/nsdeploy-agent.json`, `agentic/agent-mcp.json` |
| Browser runtime with its licence | `agentic/runtime/`, `agentic/runtime/LICENSE.txt` (Apache-2.0) |
| Site actions, one of them irreversible with a dialog | `agentic/site-actions.js`, `agentic/site.js` |
| Action bridge with six public reads for other sites | `agentic/bridge/` |

### Checks

| Check | Result |
|---|---|
| The project's conformance check on the live site | `Result: PASS`, 28 checks, no warnings, one of them a real model request (2 January 2027) |
| The project's partner check on the live site | `OK`: other sites can call it (2 January 2027) |
| Another agent site calling ours | The project's sample guesthouse asked the live site for a forecast (`agentic/README.md`, "Other agent sites") |
| The judges' six messages with the real shared model | All answered from the site's own results. Publishing was declined in the dialog, and nothing was published (2 January 2027) |
| Tests | About 580 in Python, 62 for the page and its agents, 41 for the app, browser tests at three screen sizes. Every pull request runs them |
| No sign-in, no AI key, no payment for visitors | Checked on the live site |

To run the conformance check again:

```shell
git clone https://github.com/cognizant-ai-labs/agentic-web
cd agentic-web
node conformance/check_site.mjs https://xi-lab-production-511621e9.up.railway.app/
```

It calls every action with made-up values. `/publish` refuses made-up teams and players, so nothing reaches the log. Do not use the chat while it runs: it makes one request to the shared model, and a busy minute can fail it.

### Text, pictures and licences

| Item | Status |
|---|---|
| Description, in English, with the open source we built on | `DEVPOST.md` |
| What changed during the submission period | `DEVPOST.md`, "Significant updates during the submission period", with dates from the commit history. Add later commits if you make any |
| Figures | The same in `DEVPOST.md`, the captions, the video and the live Results page: 81.0% on 37.9% of matches, 66.8% overall, women's T20 80.6% and 72.1% |
| Licences | Our code is MIT (`LICENSE`). The runtime is Apache-2.0, and the Cricsheet data ODC-BY |
| Public repository | https://github.com/WrittenByAli/xi-lab |
| No keys in the repository, pictures or video | Checked. Look once more at your own recording |

## Where each judging criterion is covered

Judges may go by the text, the video and the pictures alone. All four criteria count the same.

| Criterion | Where |
|---|---|
| Technological implementation | "How we built it" and "How it uses the open agentic web spec"; pictures 3 to 7; film scenes 4, 7, 9 and 13 |
| Design | Pictures 1 to 4 and 8; film scenes 3 to 8 |
| Potential impact | "Inspiration", "What it does" (other agent sites) and "What's next"; pictures 5 and 7; film scenes 10, 11 and 13 |
| Quality of the idea | "Inspiration" and "Challenges we ran into"; picture 3; film scenes 1, 2, 6 and 7 |
