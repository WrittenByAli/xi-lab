import { test, expect, ROUTES, gotoPage, usesMobileMenu, expectNoHorizontalOverflow } from './fixtures'

test.describe('Navigation', () => {
  test('every route is reachable from the main navigation and marks the active tab', async ({ page }) => {
    await gotoPage(page, '/')
    const mobile = await usesMobileMenu(page)
    for (const r of ROUTES) {
      if (mobile) {
        const open = page.getByRole('button', { name: 'Open menu' })
        await open.click()
        await expect(page.getByRole('button', { name: 'Close menu' })).toHaveAttribute('aria-expanded', 'true')
        const nav = page.getByRole('navigation', { name: 'Main' })
        await nav.getByRole('link', { name: new RegExp(`${r.label.replace('&', '\\&')}$`) }).click()
        // The menu closes on navigation.
        await expect(page.getByRole('button', { name: 'Open menu' })).toHaveAttribute('aria-expanded', 'false')
      } else {
        await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: r.label, exact: true }).click()
      }
      await expect(page).toHaveURL(new RegExp(`${r.path === '/' ? '/$' : r.path + '$'}`))
      await expect(page.getByRole('heading', { level: 1, name: r.heading })).toBeVisible()

      if (!mobile) {
        // Active tab: aria-current from NavLink plus the sliding underline.
        const link = page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: r.label, exact: true })
        await expect(link).toHaveAttribute('aria-current', 'page')
        await expect(link.locator('span.bg-oxblood')).toHaveCount(1)
        const others = page.getByRole('navigation', { name: 'Main' }).locator('a[aria-current="page"]')
        await expect(others).toHaveCount(1)
      } else {
        await page.getByRole('button', { name: 'Open menu' }).click()
        const active = page.getByRole('navigation', { name: 'Main' }).locator('a[aria-current="page"]')
        await expect(active).toHaveCount(1)
        await expect(active).toContainText(r.label)
        await page.getByRole('button', { name: 'Close menu' }).click()
        await expect(page.getByRole('navigation', { name: 'Main' })).toBeHidden()
      }
    }
  })

  for (const r of ROUTES) {
    test(`deep link ${r.path} renders its page without overflow`, async ({ page }) => {
      await gotoPage(page, r.path)
      await expect(page).toHaveTitle(/XI-Lab/)
      // Let the page's own data requests settle before measuring the layout.
      await page.waitForLoadState('networkidle')
      await expectNoHorizontalOverflow(page)
    })
  }

  test('the wordmark returns to the overview', async ({ page }) => {
    await gotoPage(page, '/players')
    await page.getByRole('banner').getByRole('link', { name: 'XI·Lab overview' }).click()
    await expect(page).toHaveURL(/\/$/)
    await expect(page.getByRole('heading', { level: 1, name: ROUTES[0].heading })).toBeVisible()
  })

  test('skip link is the first tab stop and moves focus to the main content', async ({ page }) => {
    await gotoPage(page, '/squad')
    await page.keyboard.press('Tab')
    const skip = page.getByRole('link', { name: 'Skip to content' })
    await expect(skip).toBeFocused()
    await expect(skip).toBeInViewport()
    await page.keyboard.press('Enter')
    await expect(page).toHaveURL(/#main$/)
    // Focus (or at least the sequential focus start point) is now inside <main>:
    // the next Tab must land on something within main, not back in the header.
    await page.keyboard.press('Tab')
    const inMain = await page.evaluate(() => !!document.activeElement?.closest('main'))
    expect(inMain).toBe(true)
  })

  test('an unknown route shows a not-found page with a way home', async ({ page }) => {
    await page.goto('/definitely-not-a-page')
    await expect(page.getByRole('heading', { level: 1, name: /not found/i })).toBeVisible()
    await page.getByRole('link', { name: /back to the overview/i }).click()
    await expect(page.getByRole('heading', { level: 1, name: ROUTES[0].heading })).toBeVisible()
  })

  test('browser back and forward move between pages', async ({ page }) => {
    await gotoPage(page, '/')
    await gotoPage(page, '/compare')
    await page.goBack()
    await expect(page.getByRole('heading', { level: 1, name: ROUTES[0].heading })).toBeVisible()
    await page.goForward()
    await expect(page.getByRole('heading', { level: 1, name: ROUTES[4].heading })).toBeVisible()
  })
})
