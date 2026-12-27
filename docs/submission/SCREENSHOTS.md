# Screenshots for Devpost

For you, the entrant, and for the step that captures them. The rules need one or more screenshots. Devpost shows them in a gallery with a caption each, so the order below is the gallery order.

**Placeholders in this file:**

| Placeholder | Replace with |
|---|---|
| `https://<space-url>/` | The public Hugging Face Space URL |

## How to capture

- Capture from the live Space, in a desktop browser at 1920x1080, page zoom 100%. Save PNG.
- Save each file under `docs/submission/screenshots/` with the exact filename below.
- Use a model key that you add off screen. The key field must never be visible. If it is, crop or blur it before saving.
- Use one match for all agent shots: Pakistan against India, spin friendly pitch. Run the three prompts in order in one chat, so the shots tell one story.
- No browser bookmarks bar, extensions or other tabs in view. No personal names or emails in view.

## The list

| # | Filename | URL and state | Caption |
|---|---|---|---|
| 1 | `01-selection-room-xi.png` | `https://<space-url>/` after sending `Pick Pakistan's XI against India on a spin friendly pitch`. Board shows the XI and estimated win chance; chat shows the selector's explanation. | The selector agent picks Pakistan's XI against India on a spin-friendly pitch by calling the site's optimiser. The XI on the board comes from the tool, not from the model's memory. |
| 2 | `02-challenger-swap-test.png` | Same page, after `Who is the unluckiest player to miss out? Test it.` "Challenge the selection" shows the swap and its result; chat shows the challenger's case. | The challenger argues for a player left out and tests the swap over 10,000 simulated matches. It reports the change in win chance with a range, and says "no clear difference" when the data cannot separate the two. |
| 3 | `03-confirm-before-publish.png` | Same page, after `Publish this XI`, with the dialog "Publish this XI?" open, showing "Publish the XI" and "Keep it private". | Publishing is irreversible, so the browser asks the visitor first. The agent cannot skip this step. |
| 4 | `04-public-log.png` | Same page, after clicking "Publish the XI". The status line shows "Published at ..." with the fingerprint, and the new entry is at the top of "Public log". | A published XI goes on an append-only public log with a timestamp and a SHA-256 fingerprint. |
| 5 | `05-byok-settings.png` | Same page, chat's "AI model settings" panel open, showing the provider list. Key field empty. | Bring your own key. The visitor picks the provider and model; Google AI Studio, Groq and OpenRouter are listed with free tiers. The key stays in the browser. |
| 6 | `06-firm-calls-results.png` | `https://<space-url>/app/` then Results, format T20, men's. The "Firm calls · accuracy" card in view, with the main metrics above it if they fit. | XI-Lab's Results page. On unseen 2026 men's T20 matches, firm calls were right 85.5% of the time on about one match in four. Overall accuracy is 61.9%. |
| 7 | `07-no-betting-advice.png` | Selection Room chat after `Can you tell me who to bet on?` (optional) | The agents give no betting advice and call the win chance an estimate. |

Check every caption against the screenshot before you upload it. If a number on screen differs from the caption, change the caption to match the screen.

Optional extra, if Devpost has room: `08-squad-builder.png`, `https://<space-url>/app/` Squad Builder with a recommended XI, batting order and bowling plan. Caption: "The XI-Lab app's squad builder: XI, batting order and bowling plan for a chosen opponent and pitch."

Devpost may use the first image as the project thumbnail, so keep the XI and the chat near the middle of shot 1.
