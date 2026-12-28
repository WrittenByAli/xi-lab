import { test, expect, gotoPage } from './fixtures'

// The overview leads with firm-call accuracy (what the app's named winners achieved on unseen
// matches) and keeps overall accuracy beside it, from the same /results response.
test.describe('Overview model health', () => {
  test('leads with firm-call accuracy and still shows accuracy on every match', async ({ page }) => {
    const res = page.waitForResponse((r) => r.url().includes('/api/results?format=t20&gender=male'))
    await gotoPage(page, '/')
    const r = await (await res).json()
    const health = page.locator('section').filter({ has: page.getByRole('heading', { name: 'How the model is doing' }) })
    const labels = health.locator('.eyebrow')
    await expect(labels.nth(1)).toHaveText("T20 firm calls (men's)")
    await expect(labels.nth(2)).toHaveText("T20 accuracy (men's)")

    const firm = r.confident_picks?.holdout_2026
    expect(firm, 'the API publishes the firm-call holdout result').toBeTruthy()
    await expect(health.getByText(`${(firm.accuracy * 100).toFixed(1)}%`, { exact: true })).toBeVisible()
    await expect(health.getByText(`which it did in ${Math.round(firm.coverage * 100)}% of held-out matches`, { exact: false })).toBeVisible()
    await expect(health.getByText(`${(r.accuracy * 100).toFixed(1)}%`, { exact: true }).first()).toBeVisible()
    await expect(health.getByText(`Across all ${r.test_matches.toLocaleString('en-US')} held-out matches`, { exact: false })).toBeVisible()
  })
})
