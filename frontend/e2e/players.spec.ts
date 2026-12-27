import { test, expect, gotoPage, chooseOption } from './fixtures'
import type { Page } from '@playwright/test'

const db = (page: Page) => page.getByRole('region', { name: 'Player database' })
const profile = (page: Page) => page.getByRole('region', { name: 'Player profile' })

async function browse(page: Page, team = 'India') {
  await db(page).getByRole('radio', { name: 'Browse a squad' }).click()
  const squad = page.waitForResponse((r) => r.url().includes(`/api/teams/${team}/squad`))
  await chooseOption(page, 'Team', new RegExp(`^${team}`), { filter: team })
  expect((await squad).status()).toBe(200)
  await expect(db(page).locator('table tbody tr').first()).toBeVisible()
}

test.describe('Players', () => {
  test.beforeEach(async ({ page }) => {
    await gotoPage(page, '/players')
  })

  test('search: debounce, results, keeper filter, clear, profile', async ({ page }) => {
    const box = db(page).getByRole('textbox', { name: 'Search players' })
    await expect(box).toBeFocused()
    await expect(db(page).getByText('Find a player')).toBeVisible()

    const qs: string[] = []
    page.on('request', (r) => {
      if (r.url().includes('/api/player/search')) qs.push(new URL(r.url()).searchParams.get('q') ?? '')
    })
    await box.pressSequentially('sharma', { delay: 40 })
    const count = db(page).getByText(/^\d+ players?$/)
    await expect(count).toBeVisible()
    expect(qs, 'one request for the settled text, none per keystroke').toEqual(['sharma'])
    const rows = db(page).locator('ul > li button')
    const n = await rows.count()
    expect(n).toBeGreaterThan(1)
    await expect(count).toHaveText(`${n} player${n === 1 ? '' : 's'}`)
    for (const t of await rows.allInnerTexts()) expect(t.toLowerCase()).toContain('sharma')
    // Results are alphabetical.
    const names = await db(page).locator('ul > li button span.text-\\[14px\\]').allInnerTexts()
    expect([...names].sort((a, b) => a.localeCompare(b))).toEqual(names)

    // Keepers-only toggle (a real switch).
    const sw = page.getByRole('switch', { name: 'Keepers only' })
    await expect(sw).not.toBeChecked()
    await page.getByText('Keepers only').click()
    await expect(sw).toBeChecked()
    const keeperRows = db(page).locator('ul > li button')
    const k = await keeperRows.count()
    if (k > 0) {
      for (const r of await keeperRows.all()) await expect(r.getByText('WK', { exact: true })).toBeVisible()
    } else {
      await expect(db(page).getByText('No players found')).toBeVisible()
    }
    // Keyboard toggles it back.
    await sw.focus()
    await page.keyboard.press('Space')
    await expect(sw).not.toBeChecked()
    await expect(db(page).locator('ul > li button')).toHaveCount(n)

    // Batting hand filter narrows the list.
    await db(page).getByRole('radiogroup', { name: 'Batting hand' }).getByRole('radio', { name: 'Left' }).click()
    for (const t of await db(page).locator('ul > li button').allInnerTexts()) expect(t).toContain('Left-hand bat')
    await db(page).getByRole('radiogroup', { name: 'Batting hand' }).getByRole('radio', { name: 'Any hand' }).click()

    // Open a profile.
    const first = db(page).locator('ul > li button', { hasText: 'Rohit Sharma' }).first()
    const fullName = 'Rohit Sharma'
    await first.click()
    await expect(first).toHaveAttribute('aria-pressed', 'true')
    const article = profile(page).locator('article')
    await expect(article).toBeVisible()
    const last = fullName.split(/\s+/).pop()!
    await expect(article.getByRole('heading', { level: 2 })).toHaveText(last)
    await expect(article.getByRole('heading', { name: 'Key stats' })).toBeVisible()
    await expect(article.getByText('Batting rating')).toBeVisible()
    await profile(page).getByRole('button', { name: 'Close profile' }).click()
    await expect(profile(page).getByText('No player selected')).toBeVisible()

    // Clear button resets the search.
    await db(page).getByRole('button', { name: 'Clear' }).click()
    await expect(box).toHaveValue('')
    await expect(box).toBeFocused()
    await expect(db(page).getByText('Find a player')).toBeVisible()

    // A query that matches nobody.
    await box.fill('qqqzzzxx')
    await expect(db(page).getByText('No players found')).toBeVisible()
  })

  test('a known player profile shows phase ratings', async ({ page }) => {
    await db(page).getByRole('textbox', { name: 'Search players' }).fill('Virat Kohli')
    await db(page).locator('ul > li button', { hasText: 'Virat Kohli' }).click()
    const article = profile(page).locator('article')
    await expect(article.getByRole('heading', { level: 2 })).toHaveText('Kohli')
    await expect(article.getByText('Batting strike rate')).toBeVisible()
    await expect(article.getByText('Powerplay')).toHaveCount(2)
    // Numbers, not NaN.
    await expect(article).not.toContainText('NaN')
  })

  test('browse a squad: team Select, role filters, name filter, sorting, unrated rows', async ({ page }) => {
    await browse(page)
    await expect(page).toHaveURL(/\?team=India$/)
    const rows = db(page).locator('table tbody tr')
    const total = await rows.count()
    expect(total).toBeGreaterThan(11)

    // Unrated players say so instead of showing placeholder numbers.
    await expect(db(page).locator('table')).not.toContainText('-50.0')
    await expect(db(page).locator('table')).not.toContainText(/^0\.5$/)

    // Default sort: batting rating, descending, unrated last.
    const batHead = db(page).locator('th', { hasText: 'Bat' })
    await expect(batHead).toHaveAttribute('aria-sort', 'descending')
    const readBat = async () => {
      const out: (number | null)[] = []
      for (const r of await rows.all()) {
        const cells = r.locator('td')
        const txt = await cells.nth(2).innerText()
        out.push(txt.startsWith('Unrated') ? null : Number(txt.trim().split(/\s+/)[0]))
      }
      return out
    }
    let bats = await readBat()
    const rated = bats.filter((v): v is number => v != null)
    expect(rated).toEqual([...rated].sort((a, b) => b - a))
    const firstUnrated = bats.indexOf(null)
    if (firstUnrated >= 0) {
      expect(bats.slice(firstUnrated).every((v) => v == null)).toBe(true)
      await expect(rows.nth(firstUnrated)).toContainText('Unrated')
    }

    // Toggle to ascending; unrated still last.
    await batHead.getByRole('button').click()
    await expect(batHead).toHaveAttribute('aria-sort', 'ascending')
    bats = await readBat()
    const asc = bats.filter((v): v is number => v != null)
    expect(asc).toEqual([...asc].sort((a, b) => a - b))
    if (firstUnrated >= 0) expect(bats[bats.length - 1]).toBeNull()

    // Name sort.
    const nameHead = db(page).locator('th', { hasText: 'Player' })
    await nameHead.getByRole('button').click()
    await expect(nameHead).toHaveAttribute('aria-sort', 'ascending')
    await expect(batHead).toHaveAttribute('aria-sort', 'none')
    const names = await rows.locator('td:first-child span.truncate').allInnerTexts()
    expect(names).toEqual([...names].sort((a, b) => a.localeCompare(b)))

    // Matches column sorts numerically.
    await db(page).locator('th', { hasText: /^M$/ }).getByRole('button').click()
    const ms = (await rows.locator('td:last-child').allInnerTexts()).map(Number)
    expect(ms).toEqual([...ms].sort((a, b) => b - a))

    // Role filters.
    const role = db(page).getByRole('radiogroup', { name: 'Role' })
    await role.getByRole('radio', { name: 'Keepers' }).click()
    const kc = await rows.count()
    expect(kc).toBeGreaterThan(0)
    for (const r of await rows.all()) await expect(r.locator('td').nth(1)).toHaveText('WK')
    await role.getByRole('radio', { name: 'Bowlers' }).click()
    for (const r of await rows.all()) await expect(r.locator('td').nth(1)).toHaveText('Bowler')
    await role.getByRole('radio', { name: 'All', exact: true }).click()
    await expect(rows).toHaveCount(total)

    // Name filter, then a filter that matches nobody, then clear.
    const filter = db(page).getByRole('textbox', { name: 'Filter squad by name' })
    await filter.fill('sharma')
    for (const t of await rows.locator('td:first-child span.truncate').allInnerTexts()) expect(t.toLowerCase()).toContain('sharma')
    await filter.fill('zzzzzz')
    await expect(db(page).getByText('Nobody matches')).toBeVisible()
    await db(page).getByRole('button', { name: 'Clear' }).click()
    await expect(rows).toHaveCount(total)

    // Selecting a row opens the profile.
    await rows.first().locator('button').click()
    await expect(profile(page).locator('article')).toBeVisible()

    // All-time scope reloads a bigger squad.
    const allReq = page.waitForResponse((r) => r.url().includes('all_time=true'))
    await db(page).getByRole('radiogroup', { name: 'Squad scope' }).getByRole('radio', { name: 'All-time' }).click()
    expect((await allReq).status()).toBe(200)
    await expect.poll(() => rows.count()).toBeGreaterThan(total)
  })

  test('deep link with ?team opens the squad in browse mode', async ({ page }) => {
    await gotoPage(page, '/players?team=India')
    await expect(db(page).getByRole('radio', { name: 'Browse a squad' })).toHaveAttribute('aria-checked', 'true')
    await expect(page.getByRole('button', { name: 'Team' })).toContainText('India')
    await expect(db(page).locator('table tbody tr').first()).toBeVisible()
  })

  test('ODI and Test: the squad shows data or an error notice, never a spinner', async ({ page, diag }) => {
    // The API answers 404 for formats with no data, and Chrome logs every 4xx
    // as "Failed to load resource". That 404 is the expected answer here.
    diag.allow(/status of 404 .*\/api\/teams\/India\/squad\?format=(odi|test)/)
    await browse(page)
    for (const f of ['ODI', 'Test']) {
      const resP = page.waitForResponse((r) => r.url().includes(`/squad?format=${f.toLowerCase()}`))
      await page.getByRole('radiogroup', { name: 'Format' }).getByRole('radio', { name: f }).click()
      const res = await resP
      if (res.ok()) await expect(db(page).locator('table tbody tr').first()).toBeVisible()
      else await expect(db(page).getByRole('alert')).toContainText(/No male data for format|Could not load/)
      await expect(db(page).locator('.shimmer')).toHaveCount(0)
    }
  })

  test('ODI profile for a T20-only player must not show T20 ratings', async ({ page }) => {
    await db(page).getByRole('textbox', { name: 'Search players' }).fill('Virat Kohli')
    await db(page).locator('ul > li button', { hasText: 'Virat Kohli' }).click()
    await expect(profile(page).locator('article')).toBeVisible()
    const resP = page.waitForResponse((r) => r.url().includes('/api/player/') && r.url().includes('format=odi'))
    await page.getByRole('radiogroup', { name: 'Format' }).getByRole('radio', { name: 'ODI' }).click()
    const res = await resP
    const body = res.ok() ? await res.json() : null
    // Either the API says there is no ODI profile, or it carries no ratings.
    if (body) expect(body.bat_rating, 'ODI bat_rating for a T20-only model').toBeNull()
    await expect(profile(page)).toContainText(/no ODI rating|No profile for this format/i)
  })
})
