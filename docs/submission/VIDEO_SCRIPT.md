# Demo video script (target 1:53, hard limit under 2:00)

For you, the entrant. Read the narration in your own voice. The rules need the project shown running in a browser, with you explaining it, public on YouTube.

**Placeholders in this file:**

| Placeholder | Replace with |
|---|---|
| `https://xi-lab-production-511621e9.up.railway.app/` | Filled in: the Railway URL |

## Before you record

- Deploy first, and record against the live site, not localhost. Judges should see the same URL they will test.
- Open the site and run each prompt once, so the models are loaded.
- No key is needed: the site's shared free model runs the agents. If you record with your own key instead, add it before you start recording, or blur it in the edit (see shot 6).
- Close other tabs. Hide bookmarks and browser extensions. Zoom the page to 110% or 125% so the text reads on a phone.
- Write down the XI and forecast the first run gave you, so you can tell if a later run differs.

## Shot list

Times are cumulative. The narration is about 269 words, which fits 1:53 at a calm pace. Cut the waits for the optimiser and the simulator with hard cuts. Never speed up the recording in a way that hides what happened.

| # | Time | On screen | Narration |
|---|---|---|---|
| 1 | 0:00 to 0:10 | `https://xi-lab-production-511621e9.up.railway.app/`. The header, "Pick the XI. Then let an agent argue with it.", then a slow scroll to the match controls. | "This is XI-Lab Selection Room, an open agentic website for picking a men's T20 XI. Two agents run in my browser, with the site's real tools, and you need no AI key to try them." |
| 2 | 0:10 to 0:30 | Scroll to the selection meeting. Type `Pick Pakistan's XI against India on a spin friendly pitch` and send. The match controls change. Cut the wait. The XI card fills in, with the forecast meter and its badge. | "I ask for Pakistan's XI against India on a spin-friendly pitch. The selector sets the match and runs the site's optimiser, so the XI comes from the tool, not the model's memory. The win chance is from a calibrated model. It makes a firm call only when one side is clear. Otherwise, too close to call." |
| 3 | 0:30 to 0:50 | Type `Who is the unluckiest player to miss out? Test the swap.` and send. Cut the wait. Point at the challenger's case and the tested result. | "The challenger argues for the best player left out and tests the swap over ten thousand simulated matches. If the range crosses zero, it says no clear difference, even when that loses its argument." |
| 4 | 0:50 to 1:00 | Type `How accurate are your forecasts?` Show the reply. | "How good are the forecasts? The answer comes from the site's own track record." |
| 5 | 1:00 to 1:17 | Type `Publish this XI`. The dialog "Publish this XI?" appears with the match and the XI. Hold two seconds. Click **Publish the XI**. The status line under the XI shows "Published ... Fingerprint ...". Press **Refresh** on "Published XIs" to show the new entry. | "Publishing writes to a public log and cannot be undone, so the action is marked irreversible. The browser shows me exactly what will be published, and the agent cannot skip this. I confirm, and it goes on the log with a timestamp and fingerprint." |
| 6 | 1:17 to 1:25 | Open **AI model settings**. Show "paid for by this site, no key needed", then the provider list. The key field must be empty or blurred. | "No key needed: the site provides a free model. Or bring your own key: it stays in my browser and goes only to the provider I pick." |
| 7 | 1:25 to 1:33 | Scroll to "Call this network from your site". Point at the network URL. | "Other agentic sites can call this network. They get public reads, like a suggested XI or a forecast. Publishing stays here." |
| 8 | 1:33 to 1:50 | Go to `https://xi-lab-production-511621e9.up.railway.app/app/results`. Show the "Firm calls · accuracy" panel for T20 men. Switch the Men's / Women's toggle to Women's and scroll to the Accuracy figure. | "Behind it is the full XI-Lab app. On 2026 matches it never trained on, its firm calls were right 81% of the time, on 38% of matches. On women's T20 it was right 72.1% across every match. For every men's match, about 67%. Not betting advice." |
| 9 | 1:50 to 1:53 | Hold on the Selection Room URL. | "XI-Lab Selection Room. Thanks for watching." |

If the cut runs long, drop shot 4 first, then shot 7. Keep shots 2, 3, 5, 6 and 8.

## Things to check in the recording

- The numbers you say must match the screen. If the Results page shows different figures after a redeploy, say the ones on screen.
- If the badge says "Too close to call", keep it. It is the common case and shot 2 covers it.
- If the challenger's verdict is "no clear difference", keep it. Shot 3 covers it.
- Call the win chance an estimate or a forecast. Never call it a tip.
- The team list includes franchise team names. That is fine, because the site shows them. Do not add any team logos or league branding of your own.

## Recording tips

- **Tool.** OBS Studio (free) or the Windows Snipping Tool screen recorder. In OBS, record a single browser window, 1920x1080, 30 fps, MP4 or MKV (remux to MP4).
- **Audio.** Record your voice in a quiet room with a headset or USB mic. You can read the narration on its own, then lay it over the screen recording.
- **Music.** None, or a track you have the rights to (for example from the YouTube Audio Library, with its licence terms). No copyrighted music without permission.
- **Logos.** No third-party trademarks or logos beyond what the site itself shows.
- **Your key.** Never show it. If it was on screen at any point, blur that part, or add the key before recording. Revoke and replace the key if it was ever visible in a raw file you share.
- **Edit.** Cut waiting time with hard cuts. Do not change what any tool returned.
- **Length.** Check the final duration is under 2:00. Aim for 1:50 to 1:55.
- **Upload.** YouTube, visibility **Public**. Title: "XI-Lab Selection Room: agents pick and test a cricket XI". In the description, add the site URL, the repository URL and "Match data: Cricsheet (ODC-BY). Not betting advice."
- **Captions.** Add English captions. Fix player names by hand after YouTube's auto-captions.
