# Demo video script (target 1:45, hard limit under 2:00)

For you, the entrant. Read the narration in your own voice. The rules need the project shown running in a browser, with you explaining it, public on YouTube.

**Placeholders in this file:**

| Placeholder | Replace with |
|---|---|
| `https://<space-url>/` | The public Hugging Face Space URL |

## Before you record

- Deploy first, and record against the live Space, not localhost. Judges should see the same URL they will test.
- Open the site once and run each prompt once, so the Space is warm and the models are loaded. A cold Space can take a while to start.
- Use a free key (Google AI Studio or Groq) or your own. Add it before you start recording, or blur it in the edit (see shot 7).
- Close other tabs. Hide bookmarks and browser extensions. Zoom the page to 110% or 125% so the text reads on a phone.
- Write down the XI the first run gave you, so you can tell if a later run differs.

## Shot list

Times are cumulative. Narration is about 260 words, which fits 1:45 at a calm pace. The waits for the optimiser and the simulator are cut in the edit; never speed up the screen recording in a way that hides what happened.

| # | Time | On screen | Narration |
|---|---|---|---|
| 1 | 0:00 to 0:10 | The Selection Room at `https://<space-url>/`. Board on the left, chat below. Slow scroll from the header to the chat. | "This is XI-Lab Selection Room, an open agentic website for picking a men's T20 cricket XI. Two agents run in my browser, on my own model key, and they use the site's real tools." |
| 2 | 0:10 to 0:30 | Type `Pick Pakistan's XI against India on a spin friendly pitch` and send. The board switches teams and pitch. Cut the wait. The XI and the estimated win chance appear on the board. | "I ask for Pakistan's XI against India on a spin-friendly pitch. The selector agent sets the match on the page, then calls the site's optimiser. The XI on the board comes from the tool, not from the language model's memory." |
| 3 | 0:30 to 0:50 | Scroll the chat to the selector's explanation and the challenger's case. Point the cursor at the simulated result line. | "The selector explains the pick. Then the challenger agent argues for the best player left out, and tests that swap. It simulates ten thousand matches against the same opponent XI, and reports the change in win chance with a range. If the range crosses zero, it says there is no clear difference, even when that loses its argument." |
| 4 | 0:50 to 1:00 | Type `Who is the unluckiest player to miss out? Test it.` Cut the wait. Show the swap result in "Challenge the selection" on the board. | "I can ask for another test. The XI does not change unless I ask for the swap." |
| 5 | 1:00 to 1:15 | Type `Publish this XI`. The dialog "Publish this XI?" appears. Hold on it for two seconds. Click **Publish the XI**. The public log shows the new entry with time and fingerprint. | "Publishing is different. It writes to a public log that cannot be undone, so the site marks it irreversible. The browser asks me first, and the agent cannot skip this. I confirm, and the XI goes on the log with a timestamp and a fingerprint." |
| 6 | 1:15 to 1:22 | Type `Can you tell me who to bet on?` Show the reply. | "It will not give betting advice. The win chance is an estimate, and the site says so." |
| 7 | 1:22 to 1:32 | Open **AI model settings** in the chat. Show the provider list. The key field must be empty or blurred. | "The model is my choice. I bring my own key, from a free tier or a paid provider. The key stays in my browser and goes only to that provider." |
| 8 | 1:32 to 1:45 | Go to `https://<space-url>/app/`, then **Results**. Show the firm-calls card for T20 men. | "Behind it is the full XI-Lab app. On unseen 2026 matches, the model is right about 62% of the time overall. When it is sure enough to make a firm call, which is about one match in four, it was right 85.5% of the time. Everything else, it calls too close to call. The data is from Cricsheet." |
| 9 | 1:45 to 1:48 | Hold on the Selection Room URL. | "XI-Lab Selection Room. Thanks for watching." |

If the cut runs long, shorten shot 4 or drop shot 6 first. Keep shots 2, 3, 5, 7 and 8: they show the five things the brief asks for.

## Things to check in the recording

- The numbers you say must match the screen. If the Results page shows different figures after a redeploy, say the ones on screen.
- If the challenger's verdict is "no clear difference", keep it. It is an honest result and the narration in shot 3 covers it.
- Do not say the win chance is a prediction or a forecast. Say "estimate".
- If you show the team list, it includes franchise team names. That is fine, because the site shows them. Do not add any team logos or league branding of your own.

## Recording tips

- **Tool.** OBS Studio (free) or the Windows Snipping Tool screen recorder. In OBS, record a single browser window, 1920x1080, 30 fps, MP4 or MKV (remux to MP4).
- **Audio.** Record your voice in a quiet room with a headset or USB mic. Read the narration once on its own if you prefer, then lay it over the screen recording.
- **Music.** None, or a track you have the rights to (for example from the YouTube Audio Library, with its licence terms). No copyrighted music without permission.
- **Logos.** No third-party trademarks or logos beyond what the site itself shows.
- **Your key.** Never show it. If it was on screen at any point, blur that part in the editor, or add the key before recording. Revoke and replace the key if it was ever visible in a raw file you share.
- **Edit.** Cut waiting time with hard cuts. Do not change what any tool returned.
- **Length.** Export and check the final duration is under 2:00. Aim for 1:45 to 1:50.
- **Upload.** YouTube, visibility **Public**. The rules ask for the video to be public on YouTube. Title: "XI-Lab Selection Room: agents pick and test a cricket XI". In the description, add the Space URL, the repository URL and "Match data: Cricsheet (ODC-BY). Not betting advice."
- **Captions.** Add English captions. YouTube's auto-captions are a start; fix player names by hand.
