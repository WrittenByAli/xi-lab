import { test, expect, gotoPage, usesMobileMenu } from './fixtures'
import type { Page } from '@playwright/test'

async function genderControl(page: Page) {
  if (await usesMobileMenu(page)) {
    const open = page.getByRole('button', { name: 'Open menu' })
    if (await open.isVisible()) await open.click()
  }
  return page.getByRole('radiogroup', { name: "Men's or women's cricket" }).locator('visible=true')
}

test.describe('Global settings', () => {
  test('theme toggle switches dark/light and persists across reloads', async ({ page }) => {
    await gotoPage(page, '/')
    const html = page.locator('html')
    await expect(html).toHaveAttribute('data-theme', 'dark')
    await page.getByRole('button', { name: 'Switch to the light ivory theme' }).click()
    await expect(html).toHaveAttribute('data-theme', 'light')
    expect(await page.evaluate(() => localStorage.getItem('xilab_theme'))).toBe('light')
    const bgLight = await page.evaluate(() => getComputedStyle(document.body).backgroundColor)

    await page.reload()
    await expect(html).toHaveAttribute('data-theme', 'light')
    await expect(page.getByRole('button', { name: 'Switch to the dark theme' })).toBeVisible()
    await expect(page.locator('meta[name="theme-color"]')).toHaveAttribute('content', '#F3F0E8')

    await page.getByRole('button', { name: 'Switch to the dark theme' }).click()
    await expect(html).toHaveAttribute('data-theme', 'dark')
    const bgDark = await page.evaluate(() => getComputedStyle(document.body).backgroundColor)
    expect(bgDark).not.toBe(bgLight)
    await page.reload()
    await expect(html).toHaveAttribute('data-theme', 'dark')
  })

  test("gender toggle persists and the women's data shows empty states, not spinners", async ({ page }) => {
    await gotoPage(page, '/')
    const womenRes = page.waitForResponse((r) => r.url().includes('/api/results?format=t20&gender=female'))
    const womenTeams = page.waitForResponse((r) => r.url().includes('/api/teams?format=t20&gender=female'))
    const group = await genderControl(page)
    await expect(group.getByRole('radio', { name: "Men's", exact: true })).toHaveAttribute('aria-checked', 'true')
    await group.getByRole('radio', { name: "Women's", exact: true }).click()
    await expect(group.getByRole('radio', { name: "Women's", exact: true })).toHaveAttribute('aria-checked', 'true')
    expect(await page.evaluate(() => localStorage.getItem('xilab_gender'))).toBe('female')
    if (await usesMobileMenu(page)) await page.getByRole('button', { name: 'Close menu' }).click()

    // The overview shows women's numbers (or says there are none), never men's.
    const w = await (await womenRes).json()
    const wTeams = (await (await womenTeams).json()) as unknown[]
    await expect(page.getByText("T20 accuracy (women's)")).toBeVisible()
    if (w.test_matches > 0) {
      await expect(page.getByText(`${(w.accuracy * 100).toFixed(1)}% accuracy on ${w.test_matches.toLocaleString('en-US')} matches`)).toBeVisible()
    } else {
      await expect(page.getByText(/No backtest file for women's T20/)).toBeVisible()
    }
    if (wTeams.length === 0) await expect(page.getByText('No team data')).toBeVisible()
    else await expect(page.getByText("Player data · women's T20")).toBeVisible()

    await page.reload()
    const again = await genderControl(page)
    await expect(again.getByRole('radio', { name: "Women's", exact: true })).toHaveAttribute('aria-checked', 'true')
    if (await usesMobileMenu(page)) await page.getByRole('button', { name: 'Close menu' }).click()

    // Women's Results page: metrics or an explanatory notice, no skeletons left behind.
    await gotoPage(page, '/results')
    if (w.test_matches > 0) await expect(page.getByRole('region', { name: 'Backtest metrics' }).getByText(`${(w.accuracy * 100).toFixed(1)}%`)).toBeVisible()
    else await expect(page.getByText('No T20 backtest yet')).toBeVisible()
    await expect(page.locator('.shimmer')).toHaveCount(0)

    // Women's team list in the XI Builder: the teams, or "No teams found", never an endless skeleton.
    await gotoPage(page, '/squad')
    await page.getByRole('button', { name: 'Load a team squad' }).click()
    const dlg = page.getByRole('dialog', { name: 'Choose a team' })
    if (wTeams.length === 0) await expect(dlg.getByText('No teams found')).toBeVisible()
    else await expect(dlg.getByRole('button').filter({ hasText: /matches · \d+ players/ }).first()).toBeVisible()
    await expect(dlg.locator('.shimmer')).toHaveCount(0)
    await page.keyboard.press('Escape')
    await expect(page.getByRole('dialog', { name: 'Choose a team' })).toBeHidden()

    // Switch back for the remaining state.
    const g = await genderControl(page)
    await g.getByRole('radio', { name: "Men's", exact: true }).click()
    expect(await page.evaluate(() => localStorage.getItem('xilab_gender'))).toBe('male')
  })
})
