# Frontend testing

The React app in `frontend/` has two test layers:

| Layer | Tool | Where | What it needs |
|---|---|---|---|
| Unit | Vitest | `frontend/src/**/*.test.ts` | Nothing (pure functions, Node environment) |
| End to end | Playwright | `frontend/e2e/*.spec.ts` | The FastAPI backend on `:8000` and the Vite dev server on `:3000` |

All commands below run from `frontend/`.

## Unit tests

```bash
npm run test:unit        # vitest run
npx vitest               # watch mode
```

Covered:

- `src/lib/format.test.ts`: `pct`, `num`, `signed` (including "never prints -0.0"), `mcInterval` (centred, narrows with n, clamped to [0, 1], no divide-by-zero), `formatDate`, format labels.
- `src/lib/players.test.ts`: the API shape conversions (`makePlayerIn`, `profileToPlayerIn`, `squadPlayerToPlayerIn`), `initials`, `surname`, `roleGroup`, `roleLabel`, bowling and batting labels, `isSpin`, `bowls`, `composition`, `compositionChecks` (open places, missing keeper, 5 bowlers in T20/ODI and 4 in Tests), `maxOversPerBowler`, `isUnrated`.
- `src/components/cricket/Ground.test.ts`: `assignSlots`, including the regression where eleven non-keepers crashed the XI Builder.

`vitest.config.ts` only includes `src/**/*.test.ts`, so vitest never picks up the Playwright specs.

## End-to-end tests

### Prerequisites

1. Install dependencies: `npm ci`.
2. Start the API on port 8000 (see `docs/DEPLOYMENT.md`). The e2e suite does not start or mock the backend except where a test injects a failure.
3. Start Vite on port 3000: `npm run dev -- --port 3000`. If nothing is listening on 3000, Playwright starts it (`webServer` with `reuseExistingServer: true`).
4. Browser: the config uses the installed Google Chrome (`channel: 'chrome'`). Without Chrome, run `npx playwright install chromium` and set `PW_CHANNEL=chromium`.

### Running

```bash
npm run test:e2e                              # all specs, all three viewports
npx playwright test --project=desktop         # one viewport: desktop | tablet | mobile
npx playwright test e2e/squad-builder.spec.ts # one file
npx playwright test -g "Compare"              # by title
npm run test:e2e:report                       # open the last HTML report
npm run typecheck:e2e                         # type-check e2e/ and playwright.config.ts
```

Environment variables:

| Variable | Default | Meaning |
|---|---|---|
| `BASE_URL` | `http://localhost:3000` | App under test, e.g. a `vite preview` build or a staging URL |
| `PW_CHANNEL` | `chrome` | `chromium` to use Playwright's bundled browser |
| `PW_WORKERS` | `3` | Parallel workers. The simulator endpoints are CPU-heavy, so more workers mostly queue on the API |
| `CI` | unset | One retry and `forbidOnly` |

Artefacts go to `test-results/` and `playwright-report/`; both are git-ignored. Traces and screenshots are kept for failures only.

### Projects (viewports)

| Project | Viewport | Navigation |
|---|---|---|
| `desktop` | 1440 x 900 | Top nav |
| `tablet` | 820 x 1180, touch | Hamburger menu (below the `lg` breakpoint) |
| `mobile` | 390 x 844, touch, DPR 3 | Hamburger menu |

### The diagnostics fixture

`e2e/fixtures.ts` exports a `test` with an automatic `diag` fixture. A test fails if the page:

- logs a `console.error`,
- throws an uncaught exception (`pageerror`),
- has a same-origin request fail at the network level (aborted navigations excepted), or
- gets any same-origin 5xx response.

A test that injects a failure on purpose allows exactly that failure with `diag.allow(/pattern/)`. The only allowances not created by injection are the API's own 404s for formats it has no data for, and Chrome logs those as console errors.

### Coverage

| Spec | Covers |
|---|---|
| `navigation.spec.ts` | Every route through the top nav (desktop) and the hamburger menu (tablet, mobile); `aria-current` plus the active underline; the menu closes on navigation; a deep link to each route with a horizontal-overflow check; wordmark to home; the skip link is the first tab stop and moves focus into `<main>`; an unknown route shows the not-found page; back and forward |
| `settings.spec.ts` | Dark and light theme: switching, `localStorage` (`xilab_theme`), the theme-color meta, persistence across reload. Men's and women's toggle: persistence (`xilab_gender`), women's numbers or an honest empty state on Overview, Results and the XI Builder team list, never men's figures and never a stuck skeleton |
| `squad-builder.spec.ts` | TeamLoader: filter, no-match state, clear button, click outside, current squad (`months=18`, as in the Selection Room), all-time scope (`all_time=true`), "Unrated" labels instead of 0.5 / -50. PlayerSearch: one debounced request, highlighted match, ArrowUp/ArrowDown/Enter, exclusion of players already added, Escape. Removing from the squad; the 11-player limit; role counts adding up to 11; "places still open" and "no wicket-keeper" checks; clear field and clear squad. Match context Selects: searchable opponent and ground, no-match filter, keyboard-only pitch with type-ahead, Escape keeps the value, toss by arrows, `aria-selected`. Optimisation: the request carries opponent, pitch and toss; 11 on the field; the win chance matches the API; an 11-name batting order; no bowler over 4 overs, 20 overs in total, every bowler in the XI; swap suggestions in points; applying a swap; "compare my XI against the optimal" (paired simulation, interval chart); back to optimal; a context change clears the stale result. The ODI switch clears the squad. A known backend bug is recorded as an expected failure |
| `simulator.spec.ts` | Loading two XIs, the run button's enabled state, the request body, three probabilities each in [0, 100] summing to 100 (within rounding, tie included), ordered 95% ranges, the probability bar, the score-range chart and its table (q10 <= median <= q90), swapping sides, the session table. Changing a team, removing a player, clearing and switching format all reset the result |
| `players.spec.ts` | Search: autofocus, one debounced request, alphabetical results, the keepers-only switch (mouse and Space key), the batting-hand filter, opening and closing a profile, the clear button, no results. A known player's phase ratings. Browse: the searchable team Select, `?team=` in the URL, sorting by name, bat and matches with `aria-sort` (unrated players always last), role filters, the name filter and its empty state, row selection, all-time scope. Deep link `?team=India`. ODI/Test: data or an error notice, never a spinner. A known backend bug is recorded as an expected failure |
| `compare.spec.ts` | Variant A from a squad, "Copy to B", one change in B, "What changes", the 7-row side-by-side table (role counts add up to 11), the opponent, the request body, the API invariants (CI contains the estimate; delta = A - B), the delta labelled in percentage points (never runs), the interval chart, the explanation, and the result clearing on change |
| `results.spec.ts` | Metric tiles that match the API, the calibration chart and its table toggle, ODI and Test metrics or notice, the empty prediction log, the log with 30 mocked records (pagination, outcome filter, row detail), and the auto-refresh switch (polls every 60 s when on, stops when off; checked with a fake clock) plus "Refresh now" |
| `errors.spec.ts` | Injected 500s, network failures and slow responses on `/api/recommend`, `/api/teams`, `/api/teams/{team}/squad`, `/api/simulate`, `/api/compare`, `/api/results`, `/api/live`, `/api/player/search` and `/api/player/{id}` (404), and the whole API down. Checks for a visible error message, a working retry, loading skeletons and overlays, and no contradictory "not trained" messages when the API simply failed |
| `responsive-a11y.spec.ts` | Every page in both themes on all three viewports: no horizontal overflow, no serious or critical axe-core violations (WCAG 2.1 A and AA), and a keyboard pass on the first custom Select (ArrowDown opens, Escape closes and keeps the value and the focus, Home/ArrowDown/Enter picks). The same checks on the XI Builder with an optimised XI and on the Players table with a profile open |

### Expected failures

Tests marked `test.fail(...)` record backend bugs the frontend must not paper over. They pass while the bug exists. When the backend is fixed, Playwright reports them as "unexpectedly passed", and the `test.fail` line should then be removed.

- `players.spec.ts`: `GET /player/{id}?format=odi` returns 200 with the player's T20 ratings for a model that has no ODI ratings.
- `squad-builder.spec.ts`: `GET /player/JJ%20Bumrah?format=t20&gender=male` returns 500.

### Writing new tests

- Import `test`, `expect` and the helpers from `./fixtures`, not from `@playwright/test`, so the diagnostics fixture applies.
- Check structure and behaviour, not exact model numbers: the trained artefacts change. Where a number must match, read it from the API response captured with `page.waitForResponse`.
- Use `page.route` for failure injection, and allow only what you inject with `diag.allow`.
- Use `test.slow()` for flows that call `/api/recommend`, `/api/simulate` or `/api/compare`.
