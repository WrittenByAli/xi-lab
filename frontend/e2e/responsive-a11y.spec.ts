import AxeBuilder from '@axe-core/playwright'
import { test, expect, ROUTES, gotoPage, loadTeam, expectNoHorizontalOverflow } from './fixtures'
import type { Page } from '@playwright/test'

/** Basic keyboard pass on the first custom Select on the page. */
async function keyboardPassOnSelect(page: Page) {
  const trigger = page.locator('button[aria-haspopup="listbox"]:visible').first()
  if ((await trigger.count()) === 0) return false
  await trigger.focus()
  const before = (await trigger.innerText()).trim()
  await page.keyboard.press('ArrowDown')
  await expect(trigger).toHaveAttribute('aria-expanded', 'true')
  const listId = await trigger.getAttribute('aria-controls')
  const list = page.locator(`[id="${listId}"]`)
  await expect(list).toBeVisible()
  const options = list.getByRole('option')
  const n = await options.count()
  expect(n).toBeGreaterThan(0)
  // Escape closes, keeps the value and returns focus to the trigger.
  await page.keyboard.press('ArrowDown')
  await page.keyboard.press('Escape')
  await expect(list).toBeHidden()
  await expect(trigger).toBeFocused()
  expect((await trigger.innerText()).trim()).toBe(before)
  // Arrow + Enter picks the next option.
  if (n > 1) {
    await page.keyboard.press('Enter')
    await expect(list).toBeVisible()
    await page.keyboard.press('Home')
    await page.keyboard.press('ArrowDown')
    const label = (await options.nth(1).locator('span.block').first().innerText()).trim()
    await page.keyboard.press('Enter')
    await expect(list).toBeHidden()
    await expect(trigger).toBeFocused()
    await expect(trigger).toContainText(label)
  }
  return true
}

async function axe(page: Page, testInfo: import('@playwright/test').TestInfo) {
  const results = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze()
  const bad = results.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical')
  const summary = bad.map((v) => `${v.impact} ${v.id}: ${v.help} (${v.nodes.length} nodes) e.g. ${v.nodes.slice(0, 3).map((n) => n.target.join(' ')).join(' | ')}`)
  await testInfo.attach('axe-violations.json', { body: JSON.stringify(results.violations, null, 2), contentType: 'application/json' })
  return summary
}

for (const theme of ['dark', 'light'] as const) {
  test.describe(`Responsive and accessibility (${theme} theme)`, () => {
    test.beforeEach(async ({ page }) => {
      await page.addInitScript((t) => localStorage.setItem('xilab_theme', t), theme)
    })

    for (const r of ROUTES) {
      test(`${r.label}: no overflow, no serious axe violations, Select keyboard pass`, async ({ page }, testInfo) => {
        await gotoPage(page, r.path)
        await page.waitForLoadState('networkidle')
        // Let entrance animations finish so contrast is measured on final colours.
        await page.waitForTimeout(1200)
        await expectNoHorizontalOverflow(page)
        const violations = await axe(page, testInfo)
        expect(violations, 'serious/critical axe violations').toEqual([])
        await keyboardPassOnSelect(page)
        await expectNoHorizontalOverflow(page)
      })
    }

    test('XI Builder with an optimised XI has no overflow or serious axe violations', async ({ page }, testInfo) => {
      test.skip(theme === 'light' && testInfo.project.name !== 'desktop', 'one light-theme pass of the heavy flow is enough')
      await gotoPage(page, '/squad')
      await loadTeam(page, 'India', { trigger: 'Load a team squad' })
      const res = page.waitForResponse((x) => x.url().endsWith('/api/recommend'))
      await page.getByRole('button', { name: 'Pick the optimal XI' }).click()
      await res
      await expect(page.getByText('Optimal XI', { exact: true })).toBeVisible()
      await page.waitForTimeout(1500)
      await expectNoHorizontalOverflow(page)
      expect(await axe(page, testInfo)).toEqual([])
    })

    test('Players browse table has no overflow or serious axe violations', async ({ page }, testInfo) => {
      await gotoPage(page, '/players?team=India')
      await expect(page.locator('table tbody tr').first()).toBeVisible()
      await page.locator('table tbody tr').first().locator('button').click()
      await expect(page.getByRole('region', { name: 'Player profile' }).locator('article')).toBeVisible()
      await page.waitForTimeout(1500)
      await expectNoHorizontalOverflow(page)
      expect(await axe(page, testInfo)).toEqual([])
    })
  })
}
