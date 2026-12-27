import { test, expect, gotoPage, loadTeam, json, type Diagnostics } from './fixtures'
import type { Page } from '@playwright/test'

/** Allow exactly the failures a test injects on `path`. */
function allowInjected(diag: Diagnostics, path: string) {
  const p = path.replace(/[.*+?^${}()|[\]\\/]/g, '\\$&')
  diag.allow(new RegExp(`status of 5\\d\\d .*${p}`))
  diag.allow(new RegExp(`http 5\\d\\d: \\w+ .*${p}`))
  diag.allow(new RegExp(`requestfailed: \\w+ .*${p}.*net::ERR_FAILED`))
  diag.allow(new RegExp(`Failed to load resource: net::ERR_FAILED @ .*${p}`))
}

const panel = (page: Page, label: string) =>
  page.locator('div.rounded-\\[4px\\]', { has: page.locator('div.eyebrow', { hasText: new RegExp(`^${label}$`) }) }).first()

const fail500 = (detail = 'Injected server error') => (r: Parameters<Parameters<Page['route']>[1]>[0]) => json(r, { detail }, 500)

test.describe('Error, empty and loading states', () => {
  test('XI Builder: /api/recommend 500, then network failure, then a successful retry', async ({ page, diag }) => {
    test.slow()
    allowInjected(diag, '/api/recommend')
    await gotoPage(page, '/squad')
    await loadTeam(page, 'India', { trigger: 'Load a team squad' })
    await page.route('**/api/recommend', fail500('Optimiser exploded'))
    const pick = page.getByRole('button', { name: 'Pick the optimal XI' })
    await pick.click()
    await expect(page.getByRole('alert')).toHaveText('Optimiser exploded')
    await expect(pick).toBeEnabled()

    await page.unroute('**/api/recommend')
    await page.route('**/api/recommend', (r) => r.abort('failed'))
    await pick.click()
    await expect(page.getByRole('alert')).toContainText('The XI-Lab API is not reachable')

    // Slow but successful retry: loading overlay, then the XI.
    await page.unroute('**/api/recommend')
    await page.route('**/api/recommend', async (r) => {
      await new Promise((res) => setTimeout(res, 1500))
      await r.continue()
    })
    await pick.click()
    await expect(page.getByRole('alert')).toHaveCount(0)
    await expect(page.getByText('Simulating candidate XIs')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Simulating…' })).toBeDisabled()
    await expect(page.getByText('Optimal XI', { exact: true })).toBeVisible({ timeout: 60_000 })
  })

  test('XI Builder: team list and squad failures are reported', async ({ page, diag }) => {
    allowInjected(diag, '/api/teams')
    await page.route(/\/api\/teams\?/, fail500())
    await gotoPage(page, '/squad')
    await page.getByRole('button', { name: 'Load a team squad' }).click()
    await expect(page.getByRole('alert')).toContainText('Could not load the team list from the API.')
    await page.keyboard.press('Escape')

    await page.unroute(/\/api\/teams\?/)
    await page.route(/\/api\/teams\/[^/]+\/squad/, fail500())
    await page.getByRole('button', { name: 'Load a team squad' }).click()
    const dialog = page.getByRole('dialog', { name: 'Choose a team' })
    await dialog.getByRole('textbox', { name: 'Filter teams' }).fill('India')
    await dialog.getByRole('button', { name: /^India\b/ }).click()
    await expect(page.getByRole('alert')).toContainText('Could not load the India squad.')
    // The popover stays open so the user can try again.
    await expect(dialog).toBeVisible()
    await page.unroute(/\/api\/teams\/[^/]+\/squad/)
    await dialog.getByRole('button', { name: /^India\b/ }).click()
    await expect(dialog).toBeHidden()
    await expect(page.getByText(/Squad · \d+ available/)).toBeVisible()
  })

  test('Simulator: network failure and slow response', async ({ page, diag }) => {
    test.slow()
    allowInjected(diag, '/api/simulate')
    await gotoPage(page, '/simulate')
    await loadTeam(page, 'India', { within: panel(page, 'Team 1') })
    await loadTeam(page, 'Australia', { within: panel(page, 'Team 2') })
    await page.route('**/api/simulate', (r) => r.abort('failed'))
    const run = page.getByRole('button', { name: /^Simulate 5,000 matches$/ })
    await run.click()
    await expect(page.getByRole('alert')).toContainText('The XI-Lab API is not reachable')
    await expect(page.getByText('No simulation yet')).toBeVisible()

    await page.unroute('**/api/simulate')
    await page.route('**/api/simulate', async (r) => {
      await new Promise((res) => setTimeout(res, 1500))
      await r.continue()
    })
    await run.click()
    await expect(page.getByRole('button', { name: /Simulating 5,000 matches…/ })).toBeDisabled()
    await expect(page.locator('section[aria-live="polite"] .shimmer').first()).toBeVisible()
    await expect(page.getByRole('alert')).toHaveCount(0)
    await expect(page.locator('section[aria-live="polite"]').getByRole('heading', { level: 2 })).toBeVisible({ timeout: 60_000 })
    await expect(page.locator('section[aria-live="polite"] .shimmer')).toHaveCount(0)
  })

  test('Compare: /api/compare 500 is shown and the button can retry', async ({ page, diag }) => {
    test.slow()
    allowInjected(diag, '/api/compare')
    await gotoPage(page, '/compare')
    await loadTeam(page, 'India', { within: panel(page, 'XI variant A') })
    await page.getByRole('button', { name: 'Copy to B' }).click()
    await loadTeam(page, 'England', { within: panel(page, 'Opponent') })
    await page.route('**/api/compare', fail500('Compare failed upstream'))
    const go = page.getByRole('button', { name: 'Compare the two XIs' })
    await go.click()
    await expect(page.getByRole('alert')).toHaveText('Compare failed upstream')
    await page.unroute('**/api/compare')
    await go.click()
    await expect(page.getByText('percentage points of win chance')).toBeVisible({ timeout: 60_000 })
    await expect(page.getByRole('alert')).toHaveCount(0)
  })

  test('Results: metrics 500 shows one error, not a contradictory "no backtest" notice', async ({ page, diag }) => {
    allowInjected(diag, '/api/results')
    await page.route(/\/api\/results\?/, fail500('Results store unavailable'))
    await gotoPage(page, '/results')
    await expect(page.getByRole('alert').filter({ hasText: 'Results store unavailable' })).toBeVisible()
    await expect(page.getByText('No T20 backtest yet')).toHaveCount(0)
  })

  test('Results: prediction log 500, then "Refresh now" recovers', async ({ page, diag }) => {
    allowInjected(diag, '/api/live')
    let fail = true
    await page.route(/\/api\/live\?/, (r) => (fail ? json(r, { detail: 'Live store down' }, 500) : json(r, [])))
    await gotoPage(page, '/results')
    await expect(page.locator('#live').getByRole('alert')).toHaveText('Live store down')
    fail = false
    await page.getByRole('button', { name: 'Refresh now' }).click()
    await expect(page.getByText('The log is empty')).toBeVisible()
  })

  test('Results: slow metrics show skeletons first', async ({ page }) => {
    await page.route(/\/api\/results\?/, async (r) => {
      await new Promise((res) => setTimeout(res, 1500))
      await r.continue()
    })
    await page.goto('/results')
    await expect(page.getByRole('region', { name: 'Backtest metrics' }).locator('.shimmer').first()).toBeVisible()
    await expect(page.getByRole('region', { name: 'Backtest metrics' }).locator('.shimmer')).toHaveCount(0, { timeout: 30_000 })
  })

  test('Players: team list failure is reported in browse mode', async ({ page, diag }) => {
    allowInjected(diag, '/api/teams')
    await page.route(/\/api\/teams\?/, fail500('Team index down'))
    await gotoPage(page, '/players')
    await page.getByRole('radio', { name: 'Browse a squad' }).click()
    await expect(page.getByRole('region', { name: 'Player database' }).getByRole('alert')).toContainText(/Team index down|team list/i)
  })

  test('Players: slow search shows skeletons, search failure shows an error', async ({ page, diag }) => {
    allowInjected(diag, '/api/player/search')
    await page.route('**/api/player/search?*', async (r) => {
      await new Promise((res) => setTimeout(res, 1500))
      await r.continue()
    })
    await gotoPage(page, '/players')
    const db = page.getByRole('region', { name: 'Player database' })
    await db.getByRole('textbox', { name: 'Search players' }).fill('kohli')
    await expect(db.locator('.shimmer').first()).toBeVisible()
    await expect(db.getByText(/^\d+ players?$/)).toBeVisible({ timeout: 30_000 })

    await page.unroute('**/api/player/search?*')
    await page.route('**/api/player/search?*', fail500('Search index offline'))
    await db.getByRole('textbox', { name: 'Search players' }).fill('rohit')
    await expect(db.getByRole('alert')).toHaveText('Search index offline', { timeout: 30_000 })
  })

  test('Players: profile 404 shows "no profile for this format"', async ({ page, diag }) => {
    diag.allow(/status of 404 .*\/api\/player\/ghost/)
    await page.route('**/api/player/search?*', (r) => json(r, [{ player_id: 'ghost', name: 'Ghost Player', bat_hand: 'R', bowl_type: 'none', is_keeper: false }]))
    await page.route('**/api/player/ghost?*', (r) => json(r, { detail: 'Player not found' }, 404))
    await gotoPage(page, '/players')
    await page.getByRole('textbox', { name: 'Search players' }).fill('ghost')
    await page.getByRole('button', { name: /Ghost Player/ }).click()
    await expect(page.getByRole('region', { name: 'Player profile' }).getByRole('status')).toContainText('This player has no T20 rating in the data.')
  })

  test('Overview: API down shows "API offline" and keeps the page usable', async ({ page, diag }) => {
    allowInjected(diag, '/api/')
    await page.route('**/api/**', (r) => r.abort('failed'))
    await page.goto('/')
    await expect(page.getByText('API offline')).toBeVisible({ timeout: 30_000 })
    await expect(page.getByRole('heading', { level: 1, name: /The numbers behind the game/ })).toBeVisible()
    // Skeletons give way to empty states once the retries give up.
    await expect(page.locator('main .shimmer')).toHaveCount(0, { timeout: 30_000 })
    // It must not claim the formats are untrained when it simply could not ask.
    await expect(page.getByText(/No backtest file for men's T20/)).toHaveCount(0)
  })
})
