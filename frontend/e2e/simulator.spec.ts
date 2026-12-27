import { test, expect, gotoPage, loadTeam, chooseOption } from './fixtures'
import type { Page } from '@playwright/test'

const panel = (page: Page, label: string) =>
  page.locator('div.rounded-\\[4px\\]', { has: page.locator('div.eyebrow', { hasText: new RegExp(`^${label}$`) }) }).first()

const pctNum = (s: string) => Number(s.replace('%', '').trim())

test.describe('Match Simulator', () => {
  test.beforeEach(async ({ page }) => {
    await gotoPage(page, '/simulate')
  })

  test('two loaded XIs simulate to valid probabilities and score ranges', async ({ page }) => {
    test.slow()
    const run = page.getByRole('button', { name: /^Simulate 5,000 matches$/ })
    await expect(run).toBeDisabled()
    await expect(page.getByText('Both sides need exactly eleven players.')).toBeVisible()
    await expect(page.getByText('No simulation yet')).toBeVisible()

    await loadTeam(page, 'India', { within: panel(page, 'Team 1') })
    await expect(panel(page, 'Team 1')).toContainText('11/11')
    await expect(panel(page, 'Team 1').getByRole('combobox')).toBeDisabled()
    await loadTeam(page, 'Australia', { within: panel(page, 'Team 2') })
    await expect(panel(page, 'Team 2')).toContainText('11/11')
    await chooseOption(page, 'Pitch', 'Seam-friendly (green)')
    await expect(run).toBeEnabled()

    const req = page.waitForRequest((r) => r.url().endsWith('/api/simulate'))
    const resP = page.waitForResponse((r) => r.url().endsWith('/api/simulate'))
    await run.click()
    const body = (await req).postDataJSON()
    expect(body.team1).toHaveLength(11)
    expect(body.team2).toHaveLength(11)
    expect(body.pitch_condition).toBe('seam_friendly')
    expect(body.n_sims).toBe(5000)
    // Team names feed the calibrated model's team-level features.
    expect(body.team1_name).toBe('India')
    expect(body.team2_name).toBe('Australia')
    const res = await resP
    expect(res.status()).toBe(200)
    const sim = await res.json()

    const results = page.locator('section[aria-live="polite"]')
    await expect(results.getByRole('heading', { level: 2 })).toContainText(/India\s*vs\s*Australia/)
    // Three probabilities: team 1, tie, team 2.
    const tie = results.locator('div.eyebrow', { hasText: /^Tie$/ }).locator('xpath=following-sibling::div[1]')
    await expect(tie).toHaveText(/^\d{1,3}\.\d%$/)
    const big = results.locator('div.font-display.tnum', { hasText: /^\d{1,3}\.\d%$/ })
    await expect(big).toHaveCount(2)
    // CountUp animates: wait until the displayed values match the response.
    await expect(big.nth(0)).toHaveText(`${(sim.team1_win_prob * 100).toFixed(1)}%`)
    await expect(big.nth(1)).toHaveText(`${(sim.team2_win_prob * 100).toFixed(1)}%`)
    const p1 = pctNum(await big.nth(0).innerText())
    const p2 = pctNum(await big.nth(1).innerText())
    const pt = pctNum(await tie.innerText())
    for (const v of [p1, p2, pt]) {
      expect(v).toBeGreaterThanOrEqual(0)
      expect(v).toBeLessThanOrEqual(100)
    }
    expect(Math.abs(p1 + p2 + pt - 100)).toBeLessThanOrEqual(0.2)
    // And the API's own numbers are a proper distribution.
    expect(Math.abs(sim.team1_win_prob + sim.team2_win_prob + sim.tie_prob - 1)).toBeLessThan(0.002)

    // 95% ranges are ordered and inside [0, 100].
    for (const t of await results.getByText(/^95% range /).allInnerTexts()) {
      const [lo, hi] = t.replace('95% range ', '').replace('%', '').split('–').map(Number)
      expect(lo).toBeGreaterThanOrEqual(0)
      expect(hi).toBeLessThanOrEqual(100)
      expect(lo).toBeLessThanOrEqual(hi)
    }
    // Simulated split bar (the second bar; the first is the calibrated forecast).
    const sumLabel = `India ${(sim.team1_win_prob * 100).toFixed(1)}%, Australia ${(sim.team2_win_prob * 100).toFixed(1)}%`
    await expect(results.getByRole('img', { name: sumLabel })).toBeVisible()

    // Calibrated forecast: whole percentages that match the API and add up to 100.
    expect(sim.model, 'T20 men has a calibrated match model').toBeTruthy()
    const m = sim.model
    expect(m.team1_win_prob + m.team2_win_prob).toBeCloseTo(1, 3)
    const modelProbs = results.getByTestId('model-prob')
    await expect(modelProbs).toHaveText([`${Math.round(m.team1_win_prob * 100)}%`, `${Math.round(m.team2_win_prob * 100)}%`])
    await expect(results.getByTestId('model-forecast')).toContainText('calibrated match model')
    // Model's call: a firm pick only at or above the validated cut-off.
    const verdict = results.getByTestId('model-verdict')
    const cp = m.confident_pick
    expect(cp?.cutoff, 'T20 men has a confident-pick cut-off').toBeTruthy()
    const fav = Math.max(m.team1_win_prob, m.team2_win_prob)
    expect(cp.pick === null).toBe(fav < cp.cutoff)
    if (cp.pick) {
      await expect(verdict).toHaveAttribute('data-kind', 'pick')
      await expect(verdict).toContainText(`${cp.pick === 'team1' ? 'India' : 'Australia'} to win`)
    } else {
      await expect(verdict).toHaveAttribute('data-kind', 'close')
      await expect(verdict).toContainText('Too close to call')
    }
    await expect(verdict).toContainText(`at least ${Math.round(cp.cutoff * 100)}% sure`)

    // Score ranges: chart plus the numbers table.
    await expect(results.getByRole('img', { name: 'Projected score ranges' })).toBeVisible()
    await results.getByRole('button', { name: 'Show the numbers' }).click()
    const rows = results.locator('table tbody tr')
    await expect(rows).toHaveCount(2)
    for (const r of await rows.all()) {
      const cells = (await r.locator('td').allInnerTexts()).slice(1).map(Number)
      const [mean, median, sd, q10, q90] = cells
      expect(q10).toBeLessThanOrEqual(median)
      expect(median).toBeLessThanOrEqual(q90)
      expect(mean).toBeGreaterThan(0)
      expect(sd).toBeGreaterThan(0)
    }
    await results.getByRole('button', { name: 'Hide the numbers' }).click()
    await expect(rows).toHaveCount(0)

    // Swapping sides clears the old result and swaps the names.
    await page.getByRole('button', { name: 'Swap the two teams' }).click()
    await expect(page.getByText('No simulation yet')).toBeVisible()
    await expect(panel(page, 'Team 1')).toContainText('Australia')
    await expect(panel(page, 'Team 2')).toContainText('India')

    // A second run adds to the session table.
    const second = page.waitForResponse((r) => r.url().endsWith('/api/simulate'))
    await run.click()
    await second
    await expect(page.getByRole('heading', { name: 'This session' })).toBeVisible()
    await expect(page.locator('section', { has: page.getByRole('heading', { name: 'This session' }) }).locator('tbody tr')).toHaveCount(2)
  })

  test('changing a team or the format resets the state', async ({ page }) => {
    await loadTeam(page, 'India', { within: panel(page, 'Team 1') })
    await loadTeam(page, 'England', { within: panel(page, 'Team 2') })
    const resP = page.waitForResponse((r) => r.url().endsWith('/api/simulate'))
    await page.getByRole('button', { name: /^Simulate 5,000 matches$/ }).click()
    await resP
    await expect(page.locator('section[aria-live="polite"]').getByRole('heading', { level: 2 })).toContainText('England')

    // Loading a different Team 2 must not leave the England result on screen
    // relabelled with the new team's name.
    await loadTeam(page, 'Australia', { within: panel(page, 'Team 2') })
    await expect(page.getByText('No simulation yet')).toBeVisible()
    await expect(page.locator('section[aria-live="polite"]').getByRole('heading', { level: 2 })).toHaveCount(0)

    // Removing a player makes the side incomplete: the run button disables.
    const first = panel(page, 'Team 2').getByRole('button', { name: /^Remove / }).first()
    await first.click()
    await expect(panel(page, 'Team 2')).toContainText('10/11')
    await expect(page.getByRole('button', { name: /^Simulate 5,000 matches$/ })).toBeDisabled()

    // Clear empties the panel.
    await panel(page, 'Team 2').getByRole('button', { name: 'Clear', exact: true }).click()
    await expect(panel(page, 'Team 2')).toContainText('0/11')
    await expect(panel(page, 'Team 2')).toContainText('Empty')

    // Format switch clears both sides and the result.
    await page.getByRole('radiogroup', { name: 'Format' }).getByRole('radio', { name: 'Test' }).click()
    await expect(panel(page, 'Team 1')).toContainText('0/11')
    await expect(page.getByText('No simulation yet')).toBeVisible()
  })
})
