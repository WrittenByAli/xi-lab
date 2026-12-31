# Screenshots for Devpost

For you, the entrant, and for the step that captures them. The rules need one or more screenshots. Devpost shows them in a gallery with a caption each, so the order below is the gallery order. Devpost may use the first image as the project thumbnail.

**Placeholders in this file:**

| Placeholder | Replace with |
|---|---|
| `https://xi-lab-production-511621e9.up.railway.app/` | Filled in: the Railway URL |

## How to capture

- Desktop shots: 1920x1080 browser window, page zoom 100%, PNG. Mobile shot: 390 px wide.
- Save each file under `docs/submission/screenshots/` with the exact filename below.
- Capture from the live site. A local run (`backend.app.space` on port 7860) shows the same pages.
- The live site needs no key, so leave the key field empty. Never save a shot that shows a key.
- Use one match for the board shots: India against Pakistan, spin friendly pitch, India batting first (the first sample prompt). Then shots 2 and 3 tell one story.
- Captured from the live site on 2026-12-31 with Playwright in Chrome. Shot 7 is from a local run of the same app, after a rounding fix to its 95% interval. Shots 2 and 4 are taller crops of the page so the whole XI card and the whole settings panel fit; shot 9 is cropped to the overview's model-health section.
- No bookmarks bar, extensions or other tabs in view. No personal names or emails in view.

## The list

| # | Filename | URL and state | Caption |
|---|---|---|---|
| 1 | `01-selection-room.png` | `https://xi-lab-production-511621e9.up.railway.app/`, desktop, top of the page: header, "Pick the XI. Then let an agent argue with it." and the three steps, with the match controls below. | The XI-Lab Selection Room: an open agentic website for picking a men's T20 XI. A selector agent picks and explains the XI, and a challenger agent argues for the player left out. |
| 2 | `02-xi-picked.png` | Same page after **Pick the XI** (or the agent's pick). The XI card shows the batting order with roles, ratings and overs, and the "Calibrated forecast" meter with its badge ("Firm call: ..." or "Too close to call"). | The XI in batting order, from the site's optimiser. The win chance comes from a calibrated match model, which names a winner only when one side reaches its cut-off. |
| 3 | `03-publish-dialog.png` | Same page after **Publish this XI**, with the dialog "Publish this XI?" open, showing the match, the XI and the buttons "Publish the XI" and "Keep it private". | Publishing is irreversible, so the page asks first and shows exactly what will go on the public log. An agent cannot skip this step. |
| 4 | `04-model-settings.png` | Selection meeting, **AI model settings** open, showing the model in use and the ways to add your own. Key field empty. | No key needed: the site provides a shared model. Visitors who prefer their own can paste a key or connect Otari or OpenRouter. Their key is saved in their browser, not on this site. |
| 5 | `05-for-agent-sites.png` | Same page, scrolled to "Call this network from your site", with the network URL, the Copy button and the file list. | Other agentic websites can run this network for their own visitors. They get only public reads, such as a suggested XI or a forecast. Publishing stays on this page. |
| 6 | `06-mobile.png` | `https://xi-lab-production-511621e9.up.railway.app/` at 390 px wide, the XI card with the forecast in view. | The Selection Room on a phone. |
| 7 | `07-app-results.png` | `https://xi-lab-production-511621e9.up.railway.app/app/results`, T20, men's. The "Firm calls · accuracy" panel in view. | XI-Lab's Results page. On 2026 men's T20 matches the model never trained on, firm calls were right 81.0% of the time, on 38% of matches. Overall accuracy was 66.8%. |
| 8 | `08-app-simulator.png` | `https://xi-lab-production-511621e9.up.railway.app/app/simulate`, T20 men's, after a run, with the "Model's call" box and the calibrated win chances in view. | The XI-Lab app's simulator. The "Model's call" gives the calibrated model's firm call, or says the match is too close to call. Here each side is its 11 most-capped recent players, before the toss, so India's chance (76%) differs from the optimiser's XI after the toss in shot 2 (89.5%). |
| 9 | `09-app-home-women.png` | `https://xi-lab-production-511621e9.up.railway.app/app/` with the Men's / Women's toggle on Women's, the "How the model is doing" section in view. | On 2026 women's T20 matches the model never trained on, it was right 72.1% of the time across all 535 matches, and 80.6% of the time when it named a winner (71% of matches). |

Check every caption against its screenshot before you upload it. If a number or label on screen differs from the caption, change the caption to match the screen.
