# Demo video: record your voice

For you, the entrant. The challenge page says the video "must include the Entrant explaining the Project (not AI generated)". The film in `D:\xi-video` is finished except for that: its narration is an AI voice. Record the 14 lines below in your own voice and rebuild it. Do not submit the version with the AI voice.

## Record

1. Use any recorder, in a quiet room with a headset or a phone close to you. Save each line as its own WAV file, with the name in the table, in `D:\xi-video\myvoice\`.
2. Read at a lively, normal pace. The 14 lines together must take 103 seconds or less, because the scenes add about 16 seconds and the limit is two minutes.
3. Say the words as written. The animation is timed to them. "XI-Lab" is said "X I Lab".
4. In Git Bash, in `D:\xi-video`, run `bash build.sh`. It takes about ten minutes. Scenes and captions re-time to your voice. Check that the length it prints is under 120.
5. Watch `out/xi-lab-demo.mp4` once from start to end before you upload it.

| # | File | Say | On screen |
|---|---|---|---|
| 1 | `01_hook.wav` | Every cricket fan has picked a dream eleven. And every one of them has been told: you got it wrong. | The 3D stadium: eleven fielders numbered, the arguments, the wickets shatter |
| 2 | `02_title.wav` | This is XI-Lab. An open agentic website, where one AI agent picks the team, and another one argues with it. | The camera flies into the ground; the two agents as captains on the pitch |
| 3 | `03_how.wav` | Open it in your browser. No sign-in. No AI key. Just tell it the match. | The live site opens, loading screen first |
| 4 | `04_pick.wav` | Pakistan against India, on a pitch that suits spin. The selector sets up the page and runs the site's own optimiser. So the eleven comes from real match data, not a chatbot's memory. | Typing the request; the XI fills in on the live site |
| 5 | `05_forecast.wav` | Then, an honest forecast. India are ahead, but not by enough. So it says: too close to call. | The calibrated forecast: Pakistan 43.1%, India 56.9% |
| 6 | `06_challenge.wav` | Now ask who was unlucky to miss out. A second agent, the challenger, makes the case. Then it has to prove it. | Asking who missed out; the two players side by side |
| 7 | `07_sim.wav` | Ten thousand simulated matches, for each eleven. This swap would cost a fifth of a point. That is no clear difference, and it says so. The pick stands. | 10,000 simulated matches; the result, 0.2 points lower: "no clear difference" |
| 8 | `08_publish.wav` | Agents can act here, but you stay in charge. Ask it to publish, and everything stops. Nothing goes public, unless you say yes. | The publish dialog on the live site; "Keep it private" |
| 9 | `13_engine.wav` | Behind every pick: two million balls, from nine thousand men's T20 matches. Each player is rated by who they faced. | Batters and bowlers linked by real match-ups |
| 10 | `09_proof.wav` | Can you trust it? On a thousand matches it never trained on, its firm calls, nearly four in ten, were right 81% of the time. Across every match, it was 67%. | 1,043 matches, 395 firm calls, 81.0% right |
| 11 | `14_holds.wav` | And it holds up elsewhere. In competitions it never trained on, it beat a standard team rating. In women's T20, it was right 72% of the time. | Seven competitions; women's T20 72.1% |
| 12 | `10_app.wav` | There's a full cricket lab, too. A match simulator. Player ratings. Head-to-head comparisons. Men's and women's cricket. | The full app: simulator, ratings, compare, results |
| 13 | `11_open.wav` | And it's open. Built to the open agentic web spec, so other sites can call these agents. They can read, but never publish. | Other sites calling the agents; read yes, publish no |
| 14 | `12_cta.wav` | XI-Lab. Pick your eleven. Then let an agent argue with it. | The site's address |

## Upload

- YouTube, visibility **Public**. Title: "XI-Lab Selection Room: agents pick and test a cricket XI". Thumbnail: `out/thumbnail.png`. Captions: `out/xi-lab-demo.en.srt`.
- In the description, add `https://xi-lab-production-511621e9.up.railway.app/`, `https://github.com/WrittenByAli/xi-lab` and "Match data: Cricsheet (ODC-BY). Not betting advice."
- Put the link in the Devpost form and in place of `<youtube-video-url>` in `DEVPOST.md`.

## If you would rather film yourself

Record the browser with OBS Studio or the Windows Snipping Tool while you talk, for under two minutes: pick an XI, ask who missed out, ask to publish and choose "Keep it private", then show the Results page. Say the numbers that are on the screen. Use no music you do not have the rights to, and show no AI key.
