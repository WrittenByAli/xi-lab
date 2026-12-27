import { test, expect, gotoPage, json } from './fixtures'

function fakeLog(n: number) {
  const teams = ['India', 'Australia', 'England', 'Pakistan', 'South Africa', 'New Zealand']
  return Array.from({ length: n }, (_, i) => {
    const settled = i % 5 !== 0
    const wp = ((i * 37) % 80) / 100 + 0.1
    const correct = settled ? i % 3 !== 0 : null
    return {
      match_id: `m${String(i).padStart(3, '0')}`,
      date: `2026-0${(i % 9) + 1}-1${i % 9}`,
      team1: teams[i % 6],
      team2: teams[(i + 1) % 6],
      predicted_wp: wp,
      actual_winner: settled ? (correct === wp >= 0.5 ? teams[i % 6] : teams[(i + 1) % 6]) : null,
      correct,
    }
  })
}

test.describe('Results & Live', () => {
  test('backtest metrics, calibration chart and its table toggle', async ({ page }) => {
    const resP = page.waitForResponse((r) => r.url().includes('/api/results?format=t20'))
    await gotoPage(page, '/results')
    const m = await (await resP).json()
    const metrics = page.getByRole('region', { name: 'Backtest metrics' })
    if (m.test_matches > 0) {
      for (const label of ['Test matches', 'Accuracy', 'Brier score', 'Log loss', 'Balanced accuracy']) await expect(metrics.getByText(label, { exact: true })).toBeVisible()
      const acc = metrics.getByText('Accuracy', { exact: true }).locator('xpath=following-sibling::div[1]')
      await expect(acc).toHaveText(`${(m.accuracy * 100).toFixed(1)}%`)
      await expect(metrics).toContainText(/pts over a coin toss/)
      const firm = m.confident_picks?.holdout_2026
      if (firm) {
        const panel = metrics.getByTestId('confident-picks')
        await expect(panel).toContainText(`${(firm.accuracy * 100).toFixed(1)}%`)
        await expect(panel).toContainText(`at least ${Math.round(m.confident_picks.cutoff * 100)}% sure`)
        await expect(panel).toContainText(`${firm.n.toLocaleString()} of ${firm.n_holdout.toLocaleString()}`)
      }
      await expect(page.getByRole('img', { name: 'Calibration plot of predicted against actual win rate' })).toBeVisible()
      const cal = page.getByRole('heading', { name: 'Calibration' }).locator('xpath=ancestor::div[contains(@class,"bg-card")][1]')
      const toggle = cal.getByRole('button', { name: 'Show the numbers' })
      await expect(toggle).toHaveAttribute('aria-expanded', 'false')
      await toggle.click()
      await expect(cal.getByRole('button', { name: 'Hide the numbers' })).toHaveAttribute('aria-expanded', 'true')
      await expect(cal.locator('table tbody tr')).toHaveCount(m.calibration.length)
      await cal.getByRole('button', { name: 'Hide the numbers' }).click()
      await expect(cal.locator('table')).toHaveCount(0)
      await expect(page.getByRole('heading', { name: 'Feature impact' })).toBeVisible()
    } else {
      await expect(page.getByText('No T20 backtest yet')).toBeVisible()
    }
    await expect(page.locator('body')).not.toContainText('NaN')
  })

  test('ODI and Test show their metrics or a "no backtest" notice', async ({ page }) => {
    await gotoPage(page, '/results')
    for (const f of ['ODI', 'Test']) {
      const resP = page.waitForResponse((r) => r.url().includes(`/api/results?format=${f.toLowerCase()}&`))
      await page.getByRole('radiogroup', { name: 'Format' }).getByRole('radio', { name: f }).click()
      const m = await (await resP).json()
      const metrics = page.getByRole('region', { name: 'Backtest metrics' })
      if (m.test_matches > 0) {
        await expect(metrics.getByText('Accuracy', { exact: true }).locator('xpath=following-sibling::div[1]')).toHaveText(`${(m.accuracy * 100).toFixed(1)}%`)
        await expect(page.getByText(`No ${f} backtest yet`)).toHaveCount(0)
      } else {
        await expect(page.getByText(`No ${f} backtest yet`)).toBeVisible()
        await expect(page.getByRole('img', { name: /Calibration plot/ })).toHaveCount(0)
      }
      await expect(metrics.locator('.shimmer')).toHaveCount(0)
    }
  })

  test('empty prediction log shows its empty state', async ({ page }) => {
    await page.route('**/api/live?*', (r) => json(r, []))
    await page.route('**/api/live/stats?*', (r) => json(r, { total: 0, correct: 0, accuracy: null }))
    await gotoPage(page, '/results')
    await expect(page.getByText('The log is empty')).toBeVisible()
    await expect(page.getByText('Nothing logged yet')).toBeVisible()
  })

  test('prediction log: pagination, outcome filter and match detail', async ({ page }) => {
    const log = fakeLog(30)
    await page.route('**/api/live?*', (r) => json(r, log))
    await page.route('**/api/live/stats?*', (r) => json(r, { total: 30, resolved: 24, correct: 16, accuracy: 16 / 24 }))
    await gotoPage(page, '/results')
    const live = page.locator('#live')
    await expect(live.getByText('30 logged · 24 settled · 66.7% correct')).toBeVisible()
    const rows = live.locator('tbody tr')
    await expect(rows).toHaveCount(12)
    await expect(live.getByText('Page 1 of 3')).toBeVisible()
    const prev = live.getByRole('button', { name: 'Previous page' })
    const next = live.getByRole('button', { name: 'Next page' })
    await expect(prev).toBeDisabled()
    await next.click()
    await expect(live.getByText('Page 2 of 3')).toBeVisible()
    await next.click()
    await expect(live.getByText('Page 3 of 3')).toBeVisible()
    await expect(rows).toHaveCount(6)
    await expect(next).toBeDisabled()
    await prev.click()
    await expect(live.getByText('Page 2 of 3')).toBeVisible()

    // Filter resets to page 1 and shows only the matching outcome.
    await live.getByRole('radiogroup', { name: 'Filter by outcome' }).getByRole('radio', { name: 'Awaiting' }).click()
    await expect(rows).toHaveCount(log.filter((p) => p.correct == null).length)
    for (const r of await rows.all()) await expect(r.locator('td').last()).toHaveText('Awaiting')
    await expect(live.getByText(/Page \d of \d/)).toHaveCount(0)
    await live.getByRole('radiogroup', { name: 'Filter by outcome' }).getByRole('radio', { name: 'Missed' }).click()
    for (const r of await rows.all()) await expect(r.locator('td').last()).toHaveText('Missed')

    // Selecting a row shows the detail.
    await live.getByRole('radiogroup', { name: 'Filter by outcome' }).getByRole('radio', { name: 'All', exact: true }).click()
    await expect(live.getByText('Select a match')).toBeVisible()
    await rows.nth(1).click()
    const detail = live.locator('aside')
    await expect(detail.getByText(`match ${log[1].match_id}`)).toBeVisible()
    await expect(detail).toContainText(`${(log[1].predicted_wp * 100).toFixed(0)}%`)
    await expect(detail).toContainText(`${((1 - log[1].predicted_wp) * 100).toFixed(0)}%`)
  })

  test('auto-refresh toggle controls polling; refresh button refetches', async ({ page }) => {
    await page.clock.install()
    let liveCalls = 0
    await page.route('**/api/live?*', (r) => {
      liveCalls++
      return json(r, fakeLog(3))
    })
    await page.route('**/api/live/stats?*', (r) => json(r, { total: 3, resolved: 2, correct: 1, accuracy: 0.5 }))
    await gotoPage(page, '/results')
    await expect(page.locator('#live tbody tr')).toHaveCount(3)
    const sw = page.getByRole('switch', { name: 'Auto-refresh every minute' })
    await expect(sw).toBeChecked()
    const start = liveCalls

    await page.clock.runFor(61_000)
    await expect.poll(() => liveCalls).toBeGreaterThan(start)

    await page.getByText('Auto-refresh every minute').click()
    await expect(sw).not.toBeChecked()
    const afterOff = liveCalls
    await page.clock.runFor(125_000)
    // Give any (wrong) refetch a moment to arrive.
    await page.waitForTimeout(300)
    expect(liveCalls).toBe(afterOff)

    await page.getByRole('button', { name: 'Refresh now' }).click()
    await expect.poll(() => liveCalls).toBe(afterOff + 1)
  })
})
