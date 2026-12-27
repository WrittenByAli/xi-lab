import { test as base, expect, type Page, type Route } from '@playwright/test'

/**
 * Shared fixture: every test fails if the page logs a console error, throws
 * an uncaught exception, has a same-origin request fail at the network level,
 * or receives a 5xx response, unless the test has explicitly allowed it with
 * `diag.allow(pattern)` (used only for errors the test injects itself).
 */
export interface Diagnostics {
  /** Allow problems whose text matches this pattern (deliberately injected failures). */
  allow: (pattern: RegExp) => void
  problems: string[]
}

export const test = base.extend<{ diag: Diagnostics }>({
  diag: [
    async ({ page, baseURL }, use, testInfo) => {
      const origin = new URL(baseURL ?? 'http://localhost:3000').origin
      const allowed: RegExp[] = []
      const problems: string[] = []
      const isAllowed = (s: string) => allowed.some((r) => r.test(s))
      const record = (s: string) => {
        if (!isAllowed(s)) problems.push(s)
      }

      page.on('console', (msg) => {
        if (msg.type() !== 'error') return
        const loc = msg.location()
        record(`console.error: ${msg.text()} @ ${loc.url}:${loc.lineNumber}`)
      })
      page.on('pageerror', (err) => record(`pageerror: ${err.message}`))
      page.on('requestfailed', (req) => {
        if (!req.url().startsWith(origin)) return
        const why = req.failure()?.errorText ?? ''
        // Navigations and aborted in-flight fetches when a test ends or a route
        // changes are not app failures.
        if (/ERR_ABORTED|NS_BINDING_ABORTED/.test(why)) return
        record(`requestfailed: ${req.method()} ${req.url()} ${why}`)
      })
      page.on('response', (res) => {
        if (res.status() >= 500 && res.url().startsWith(origin)) record(`http ${res.status()}: ${res.request().method()} ${res.url()}`)
      })

      await use({ allow: (r) => allowed.push(r), problems })

      if (problems.length) {
        await testInfo.attach('diagnostics', { body: problems.join('\n'), contentType: 'text/plain' })
      }
      expect(problems, 'console errors, page errors, failed requests or 5xx responses').toEqual([])
    },
    { auto: true },
  ],
})

export { expect }
export type { Page, Route }

/* -------------------------------------------------------------------------- */
/* Helpers                                                                    */
/* -------------------------------------------------------------------------- */

export const ROUTES = [
  { path: '/', label: 'Overview', heading: /The numbers behind the game/ },
  { path: '/squad', label: 'XI Builder', heading: /Pick the eleven/ },
  { path: '/simulate', label: 'Match Simulator', heading: /Play it out/ },
  { path: '/players', label: 'Players', heading: /Every player, ball by ball/ },
  { path: '/compare', label: 'Compare', heading: /One change, measured/ },
  { path: '/results', label: 'Results & Live', heading: /Keeping score on ourselves/ },
] as const

/** True when the layout shows the hamburger menu instead of the top nav (< lg). */
export async function usesMobileMenu(page: Page) {
  return (page.viewportSize()?.width ?? 1440) < 1024
}

export async function expectNoHorizontalOverflow(page: Page) {
  const { sw, iw, offenders } = await page.evaluate(() => {
    const iw = window.innerWidth
    const offenders: string[] = []
    if (document.documentElement.scrollWidth > iw) {
      for (const el of Array.from(document.querySelectorAll<HTMLElement>('body *'))) {
        const r = el.getBoundingClientRect()
        if (r.right > iw + 1 && r.width > 0) {
          // Skip elements inside a horizontally scrollable container: that overflow is intended.
          let p: HTMLElement | null = el.parentElement
          let clipped = false
          while (p) {
            const ox = getComputedStyle(p).overflowX
            if (ox === 'auto' || ox === 'scroll' || ox === 'hidden' || ox === 'clip') {
              clipped = true
              break
            }
            p = p.parentElement
          }
          if (!clipped) offenders.push(`${el.tagName.toLowerCase()}.${String(el.className).slice(0, 60)} right=${Math.round(r.right)}`)
        }
        if (offenders.length > 5) break
      }
    }
    return { sw: document.documentElement.scrollWidth, iw, offenders }
  })
  expect(sw, `horizontal overflow (scrollWidth ${sw} > innerWidth ${iw}); offenders: ${offenders.join(' | ')}`).toBeLessThanOrEqual(iw)
}

/** Opens a custom Select by its accessible name and picks an option by label. */
export async function chooseOption(page: Page, comboName: string | RegExp, option: string | RegExp, opts: { filter?: string } = {}) {
  const trigger = page.getByRole('button', { name: comboName })
  await trigger.click()
  const list = page.getByRole('listbox', { name: comboName })
  await expect(list).toBeVisible()
  if (opts.filter) await page.getByRole('textbox', { name: 'Filter options' }).fill(opts.filter)
  await list.getByRole('option', { name: option }).first().click()
  await expect(list).toBeHidden()
}

/** Loads a team squad through a TeamLoader popover. `scope` picks current or all-time. */
export async function loadTeam(
  page: Page,
  team: string,
  opts: { trigger?: string | RegExp; within?: ReturnType<Page['locator']>; scope?: 'current' | 'all_time' } = {},
) {
  const scopeRoot = opts.within ?? page
  await scopeRoot.getByRole('button', { name: opts.trigger ?? /Load/ }).first().click()
  const dialog = page.getByRole('dialog', { name: 'Choose a team' })
  await expect(dialog).toBeVisible()
  if (opts.scope === 'all_time') await dialog.getByRole('radio', { name: 'All-time' }).click()
  await dialog.getByRole('textbox', { name: 'Filter teams' }).fill(team)
  const btn = dialog.getByRole('button', { name: new RegExp(`^${team}\\b`) })
  await expect(btn).toBeVisible()
  const squad = page.waitForResponse((r) => r.url().includes(`/api/teams/${encodeURIComponent(team)}/squad`))
  await btn.click()
  const res = await squad
  expect(res.status()).toBe(200)
  await expect(dialog).toBeHidden()
  return res
}

/** Navigates and waits for the route's heading. */
export async function gotoPage(page: Page, path: string) {
  await page.goto(path)
  const r = ROUTES.find((x) => x.path === path.split('?')[0].split('#')[0])
  if (r) await expect(page.getByRole('heading', { level: 1, name: r.heading })).toBeVisible()
}

/** Adds a player through a PlayerSearch combobox. */
export async function addByName(page: Page, combobox: ReturnType<Page['locator']>, query: string, pick: string | RegExp) {
  await combobox.fill(query)
  const listId = await combobox.getAttribute('aria-controls')
  const list = page.locator(`[id="${listId}"]`)
  await expect(list).toBeVisible()
  await list.getByRole('option', { name: pick }).first().click()
}

export function json(route: Route, body: unknown, status = 200) {
  return route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
}
