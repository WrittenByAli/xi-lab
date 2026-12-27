import { test, expect, gotoPage, loadTeam, addByName } from './fixtures'
import type { Page } from '@playwright/test'

const panel = (page: Page, label: string) =>
  page.locator('div.rounded-\\[4px\\]', { has: page.locator('div.eyebrow', { hasText: new RegExp(`^${label}$`) }) }).first()

test.describe('Compare', () => {
  test('two XIs against one opponent: table, interval chart and a delta in percentage points', async ({ page }) => {
    test.slow()
    await gotoPage(page, '/compare')
    const go = page.getByRole('button', { name: 'Compare the two XIs' })
    await expect(go).toBeDisabled()
    await expect(page.getByText('All three sides need exactly eleven players.')).toBeVisible()
    await expect(page.getByText('No comparison yet')).toBeVisible()

    const a = panel(page, 'XI variant A')
    const b = panel(page, 'XI variant B')
    await loadTeam(page, 'India', { within: a })
    await expect(a).toContainText('11/11')
    await a.getByRole('button', { name: 'Copy to B' }).click()
    await expect(b).toContainText('11/11')
    await expect(page.getByText('The two XIs have the same players.')).toBeVisible()

    // Change one player in B.
    const removed = (await b.getByRole('button', { name: /^Remove / }).first().getAttribute('aria-label'))!.replace('Remove ', '')
    await b.getByRole('button', { name: /^Remove / }).first().click()
    await expect(b).toContainText('10/11')
    const profile = page.waitForResponse((r) => r.url().includes('/api/player/') && !r.url().includes('search'))
    await addByName(page, b.getByRole('combobox'), 'Rashid Khan', /Rashid Khan/)
    await profile
    await expect(b).toContainText('11/11')
    await expect(b.getByRole('combobox')).toBeDisabled()
    await expect(b.getByRole('combobox')).toHaveAttribute('placeholder', 'XI is full')

    // What changes.
    const changes = page.getByRole('heading', { name: 'What changes' }).locator('xpath=../..')
    await expect(changes.getByText('In B, not A').locator('xpath=..')).toContainText('Rashid Khan')
    await expect(changes.getByText('In A, not B').locator('xpath=..')).toContainText(removed)

    // Side-by-side table, built before any simulation.
    const table = page.locator('table', { has: page.getByRole('columnheader', { name: 'Edge' }) })
    await expect(table.locator('tbody tr')).toHaveCount(7)
    for (const label of ['Top-6 batting rating', 'Best-5 bowling rating', 'Bowling options', 'Batters', 'Bowlers', 'All-rounders', 'Keepers']) {
      await expect(table.locator('tbody tr', { hasText: label })).toBeVisible()
    }
    await expect(table).not.toContainText('NaN')
    // Role counts on each side add up to 11.
    const sum = async (col: number) => {
      let s = 0
      for (const label of ['Batters', 'Bowlers', 'All-rounders', 'Keepers']) s += Number(await table.locator('tbody tr', { hasText: label }).locator('td').nth(col).innerText())
      return s
    }
    expect(await sum(1)).toBe(11)
    expect(await sum(3)).toBe(11)

    await expect(go).toBeDisabled()
    await loadTeam(page, 'Australia', { within: panel(page, 'Opponent') })
    await expect(go).toBeEnabled()

    const req = page.waitForRequest((r) => r.url().endsWith('/api/compare'))
    const resP = page.waitForResponse((r) => r.url().endsWith('/api/compare'))
    await go.click()
    const body = (await req).postDataJSON()
    expect(body.team1_a).toHaveLength(11)
    expect(body.team1_b).toHaveLength(11)
    expect(body.opponent).toHaveLength(11)
    expect(body.n_sims).toBe(10000)
    const res = await resP
    expect(res.status()).toBe(200)
    const cmp = await res.json()
    expect(cmp.ci_lower).toBeLessThanOrEqual(cmp.delta_wp)
    expect(cmp.delta_wp).toBeLessThanOrEqual(cmp.ci_upper)
    expect(Math.abs(cmp.team_a_wp - cmp.team_b_wp - cmp.delta_wp)).toBeLessThan(0.002)

    const out = page.locator('section[aria-live="polite"]')
    await expect(out.getByText(/Paired simulation · 10,000 matches each against Australia/)).toBeVisible()
    const delta = out.getByText('Difference (A − B)').locator('xpath=following-sibling::div[1]')
    await expect(delta).toHaveText(new RegExp(`^${(cmp.delta_wp * 100 > 0 ? '\\+' : '')}${(cmp.delta_wp * 100).toFixed(1).replace('-', '-')}$`))
    // The unit is percentage points of win chance, never runs.
    await expect(out.getByText('percentage points of win chance')).toBeVisible()
    await expect(out.getByText(/\[[+-]?\d+\.\d, [+-]?\d+\.\d\] pts/)).toBeVisible()
    await expect(out).not.toContainText(/\bruns?\b/i)
    await expect(out.getByRole('img', { name: /Estimate .* 95% interval/ })).toBeVisible()
    await expect(out.getByRole('status')).toContainText(/interval/)
    for (const t of await out.locator('div.font-display.tnum', { hasText: /%$/ }).allInnerTexts()) {
      const v = Number(t.replace('%', ''))
      expect(v).toBeGreaterThanOrEqual(0)
      expect(v).toBeLessThanOrEqual(100)
    }

    // Any change clears the result.
    await b.getByRole('button', { name: 'Clear', exact: true }).click()
    await expect(page.getByText('No comparison yet')).toBeVisible()
  })
})
