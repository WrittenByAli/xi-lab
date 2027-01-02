import { test, expect, gotoPage, loadTeam, chooseOption, addByName } from './fixtures'
import type { Page } from '@playwright/test'

interface SquadPlayer {
  player_id: string
  name: string
  bat_rating: number
  bowl_rating: number
}

const bench = (page: Page) => page.getByRole('region', { name: 'Squad', exact: true })
const field = (page: Page) => page.getByRole('list', { name: 'Players on the ground' })
const analysis = (page: Page) => page.getByRole('complementary', { name: 'Selection analysis' })
const card = (page: Page, title: string) => analysis(page).locator('div.eyebrow', { hasText: title }).locator('xpath=..')

test.describe('XI Builder', () => {
  test.beforeEach(async ({ page }) => {
    await gotoPage(page, '/squad')
  })

  test('TeamLoader: filter, current squad, all-time scope', async ({ page }) => {
    await expect(page.getByText('No squad loaded')).toBeVisible()
    await expect(bench(page).getByText('Start with a squad')).toBeVisible()

    // Filter that matches nothing.
    await page.getByRole('button', { name: 'Load a team squad' }).click()
    const dialog = page.getByRole('dialog', { name: 'Choose a team' })
    await expect(dialog.getByRole('textbox', { name: 'Filter teams' })).toBeFocused()
    await dialog.getByRole('textbox', { name: 'Filter teams' }).fill('zzzz-no-team')
    await expect(dialog.getByText('No teams found')).toBeVisible()
    // Clear button empties the filter and the full list comes back.
    await dialog.getByRole('button', { name: 'Clear' }).click()
    await expect(dialog.getByRole('textbox', { name: 'Filter teams' })).toHaveValue('')
    expect(await dialog.getByRole('button').filter({ hasText: /matches · \d+ players/ }).count()).toBeGreaterThan(5)
    // Click outside closes it.
    await page.getByRole('heading', { level: 1 }).click()
    await expect(dialog).toBeHidden()

    // Current squad.
    const res = await loadTeam(page, 'India', { trigger: 'Load a team squad' })
    expect(res.url()).toContain('months=18')
    const data = (await res.json()) as { players: SquadPlayer[]; all_time: boolean }
    expect(data.all_time).toBe(false)
    const expected = Math.min(18, data.players.length)
    await expect(page.locator('section[aria-label="Squad and match context"]').getByText('India', { exact: true })).toBeVisible()
    await expect(bench(page).getByText(`Squad · ${expected} available`)).toBeVisible()
    await expect(bench(page).getByRole('button', { name: /, put .+ on the field$/ })).toHaveCount(expected)
    // Unrated players are labelled, not shown as 0.5 / -50.
    const shown = data.players.slice(0, 18)
    const unrated = shown.filter((p) => p.bat_rating === 0.5 && p.bowl_rating === -50)
    await expect(bench(page).getByText('Unrated', { exact: true })).toHaveCount(unrated.length)
    await expect(bench(page).getByText('-50.0')).toHaveCount(0)

    // All-time scope.
    const all = await loadTeam(page, 'India', { trigger: 'Load a team squad', scope: 'all_time' })
    expect(all.url()).toContain('all_time=true')
    expect(((await all.json()) as { all_time: boolean }).all_time).toBe(true)
  })

  test('add by name (debounced, highlighted, keyboard), remove, 11-player limit and composition checks', async ({ page }) => {
    await loadTeam(page, 'India', { trigger: 'Load a team squad' })
    const before = await bench(page).getByRole('button', { name: /, put .+ on the field$/ }).count()

    // Debounce: typing fast fires at most one search request for the final text.
    const searches: string[] = []
    page.on('request', (r) => {
      if (r.url().includes('/api/player/search')) searches.push(new URL(r.url()).searchParams.get('q') ?? '')
    })
    const box = page.getByRole('combobox').first()
    await box.pressSequentially('koh', { delay: 30 })
    const listId = await box.getAttribute('aria-controls')
    const list = page.locator(`[id="${listId}"]`)
    await expect(list).toBeVisible()
    expect(searches).toEqual(['koh'])
    await expect(box).toHaveAttribute('aria-expanded', 'true')
    // The matched part of each name is highlighted.
    await expect(list.locator('mark').first()).toHaveText(/koh/i)
    // Keyboard selection: ArrowDown moves the active option, Enter picks it.
    const options = list.getByRole('option')
    const n = await options.count()
    expect(n).toBeGreaterThan(0)
    await expect(options.nth(0)).toHaveAttribute('aria-selected', 'true')
    let pickedIndex = 0
    if (n > 1) {
      await box.press('ArrowDown')
      await expect(options.nth(1)).toHaveAttribute('aria-selected', 'true')
      await box.press('ArrowUp')
      await expect(options.nth(0)).toHaveAttribute('aria-selected', 'true')
    }
    // Prefer Virat Kohli if listed.
    const names = await options.allInnerTexts()
    const vk = names.findIndex((t) => t.includes('Virat Kohli'))
    if (vk > 0) {
      for (let i = 0; i < vk; i++) await box.press('ArrowDown')
      pickedIndex = vk
    }
    const pickedName = names[pickedIndex].split('\n')[0].trim()
    const profile = page.waitForResponse((r) => r.url().includes('/api/player/') && !r.url().includes('search'))
    await box.press('Enter')
    await expect(list).toBeHidden()
    await expect(box).toHaveValue('')
    await profile
    await expect(bench(page).getByRole('button', { name: `put ${pickedName} on the field` })).toBeVisible()
    await expect(bench(page).getByText(new RegExp(`Squad · ${before + 1} available`))).toBeVisible()
    await expect(page.getByText('India', { exact: true }).first()).toBeVisible()

    // The added player is excluded from later searches.
    await box.fill('kohli')
    await expect(list).toBeVisible()
    await expect(list.getByRole('option', { name: pickedName, exact: false })).toHaveCount(0)
    await box.press('Escape')
    await expect(list).toBeHidden()
    await box.fill('')

    // Remove from the squad.
    await bench(page).getByRole('button', { name: `Remove ${pickedName} from the squad` }).click()
    await expect(bench(page).getByText(`Squad · ${before} available`)).toBeVisible()

    // Fill the field: 11 is the limit.
    const put = bench(page).getByRole('button', { name: /, put .+ on the field$/ })
    // Click distinct players by name: a row that just left the bench is still fading out.
    const labels = (await put.evaluateAll((els) => els.map((e) => e.querySelector('.sr-only')?.textContent?.replace(/^, /, '') ?? ''))).slice(0, 12)
    for (const label of labels.slice(0, 11)) await bench(page).getByRole('button', { name: label }).click()
    await expect(field(page).getByRole('button', { name: /, send .+ back to the squad$/ })).toHaveCount(11)
    const twelfth = bench(page).getByRole('button', { name: labels[11] })
    await expect(twelfth).toBeDisabled()
    await expect(twelfth).toHaveAttribute('title', /The XI is full/)
    await expect(analysis(page).getByText(/place.? still open/)).toHaveCount(0)

    // Role distribution adds up to 11.
    const dist = card(page, 'Role distribution')
    const counts = await dist.locator('dd').allInnerTexts()
    const roleTotal = counts.slice(0, 4).reduce((s, v) => s + Number(v), 0)
    expect(roleTotal).toBe(11)

    // Take one off: the check reports the open place and the bench re-enables.
    await field(page).getByRole('button', { name: /, send .+ back to the squad$/ }).first().click()
    await expect(field(page).getByRole('button', { name: /, send .+ back to the squad$/ })).toHaveCount(10)
    await expect(analysis(page).getByText('1 place still open.')).toBeVisible()
    await expect(twelfth).toBeEnabled()

    await page.getByRole('button', { name: 'Clear field' }).click()
    await expect(field(page).getByRole('button')).toHaveCount(0)
    await expect(analysis(page).getByText('Nobody on the field yet.')).toBeVisible()

    // Composition check: an XI without a keeper is flagged.
    const nonKeepers: string[] = []
    for (const row of await bench(page).locator('li').all()) {
      if ((await row.getByText('WK', { exact: true }).count()) > 0) continue
      const label = (await row.getByRole('button', { name: /, put .+ on the field$/ }).locator('.sr-only').textContent())?.replace(/^, /, '')
      if (label) nonKeepers.push(label)
    }
    expect(nonKeepers.length, 'India squad should have 11+ non-keepers').toBeGreaterThanOrEqual(11)
    for (const label of nonKeepers.slice(0, 11)) await bench(page).getByRole('button', { name: label }).click()
    await expect(field(page).getByRole('button', { name: /, send .+ back to the squad$/ })).toHaveCount(11)
    await expect(analysis(page).getByText('No wicket-keeper selected.')).toBeVisible()

    // Clear squad empties everything.
    await bench(page).getByRole('button', { name: 'Clear squad' }).click()
    await expect(page.getByText('No squad loaded')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Pick the optimal XI' })).toBeDisabled()
  })

  test('match context Selects: mouse, keyboard and type-ahead', async ({ page }) => {
    // Opponent: searchable listbox with a filter box.
    await chooseOption(page, 'Opponent', /^Australia/, { filter: 'Austr' })
    await expect(page.getByRole('button', { name: 'Opponent' })).toContainText('Australia')

    // Ground: filter that matches nothing, then a real ground.
    await page.getByRole('button', { name: 'Ground' }).click()
    await page.getByRole('textbox', { name: 'Filter options' }).fill('zzzz')
    await expect(page.getByRole('listbox', { name: 'Ground' }).getByText('No matches')).toBeVisible()
    await page.getByRole('button', { name: 'Clear filter' }).click()
    await page.getByRole('textbox', { name: 'Filter options' }).fill('Wankhede')
    await expect(page.getByRole('listbox', { name: 'Ground' }).getByRole('option', { name: /Wankhede/ }).first()).toBeVisible()
    await page.keyboard.press('Enter')
    await expect(page.getByRole('button', { name: 'Ground' })).toContainText('Wankhede')

    // Pitch: keyboard only. ArrowDown opens, type-ahead jumps, Enter picks.
    const pitch = page.getByRole('button', { name: 'Pitch' })
    await pitch.focus()
    await page.keyboard.press('ArrowDown')
    const list = page.getByRole('listbox', { name: 'Pitch' })
    await expect(list).toBeVisible()
    await expect(pitch).toHaveAttribute('aria-expanded', 'true')
    await expect(list).toBeFocused()
    await page.keyboard.type('sp')
    await expect(list).toHaveAttribute('aria-activedescendant', /.+/)
    const activeId = await list.getAttribute('aria-activedescendant')
    await expect(page.locator(`[id="${activeId}"]`)).toContainText('Spin-friendly')
    await page.keyboard.press('Enter')
    await expect(list).toBeHidden()
    await expect(pitch).toBeFocused()
    await expect(pitch).toContainText('Spin-friendly (turning)')
    await expect(page.getByText('Extra bite for spinners specifically.')).toBeVisible()

    // Escape closes without changing the value.
    await page.keyboard.press('Enter')
    await expect(list).toBeVisible()
    await page.keyboard.press('Home')
    await page.keyboard.press('Escape')
    await expect(list).toBeHidden()
    await expect(pitch).toContainText('Spin-friendly (turning)')

    // Toss via arrows.
    const toss = page.getByRole('button', { name: 'Toss' })
    await toss.focus()
    await page.keyboard.press('Enter')
    await page.keyboard.press('ArrowDown')
    await page.keyboard.press('Enter')
    await expect(toss).toContainText('Bat first')
    // The selected option is marked for assistive tech.
    await toss.click()
    await expect(page.getByRole('listbox', { name: 'Toss' }).getByRole('option', { name: 'Bat first' })).toHaveAttribute('aria-selected', 'true')
    await page.keyboard.press('Escape')
  })

  test('optimise: XI, batting order, bowling allocation, swaps, compare against optimal', async ({ page }) => {
    test.slow() // recommend + compare are CPU-heavy on the API
    await loadTeam(page, 'India', { trigger: 'Load a team squad' })
    await chooseOption(page, 'Opponent', /^Australia/, { filter: 'Austr' })
    await chooseOption(page, 'Pitch', 'Batting-friendly')
    await chooseOption(page, 'Toss', 'Bowl first')

    const req = page.waitForRequest((r) => r.url().endsWith('/api/recommend') && r.method() === 'POST')
    const resP = page.waitForResponse((r) => r.url().endsWith('/api/recommend'))
    await page.getByRole('button', { name: 'Pick the optimal XI' }).click()
    const body = (await req).postDataJSON()
    expect(body.opponent_team).toBe('Australia')
    expect(body.opponent_months).toBe(18)
    expect(body.pitch_condition).toBe('batting_friendly')
    expect(body.toss_decision).toBe('bowl')
    expect(body.format).toBe('t20')
    expect(body.squad.length).toBeGreaterThanOrEqual(11)
    await expect(page.getByRole('button', { name: 'Simulating…' })).toBeDisabled()
    const res = await resP
    expect(res.status()).toBe(200)
    const rec = await res.json()

    // XI on the field and the headline.
    await expect(page.getByText('Optimal XI', { exact: true })).toBeVisible()
    await expect(field(page).getByRole('button', { name: /, send .+ back to the squad$/ })).toHaveCount(11)
    const wp = page.getByText('simulated win chance of the optimal XI').locator('xpath=preceding-sibling::span[1]')
    await expect(wp).toHaveText(/^\d{1,3}\.\d%$/)
    await expect(wp).toHaveText(`${(rec.win_prob * 100).toFixed(1)}%`)

    // Batting order: 11 names, numbered 1..11.
    const order = card(page, 'Batting order').locator('ol > li')
    await expect(order).toHaveCount(11)
    await expect(order.first()).toContainText('1')

    // Bowling allocation: nobody over 4 overs, 20 overs in total.
    const bowling = card(page, 'Bowling allocation')
    const overs = (await bowling.locator('li span.stat').allInnerTexts()).map((t) => Number(t.replace(' ov', '')))
    expect(overs.length).toBeGreaterThanOrEqual(5)
    for (const o of overs) expect(o).toBeLessThanOrEqual(4)
    expect(overs.reduce((s, o) => s + o, 0)).toBe(20)
    await expect(bowling).toContainText(`20 overs across ${overs.length} bowlers · cap 4 each`)
    // Every bowler in the plan is in the XI.
    const xiIds = new Set(rec.xi.map((p: { player_id: string }) => p.player_id))
    for (const id of Object.keys(rec.bowling_plan)) expect(xiIds.has(id)).toBe(true)

    // Swap suggestions.
    const swapCard = card(page, 'Swap impact')
    await expect(swapCard).toBeVisible()
    const swapButtons = swapCard.getByRole('button')
    expect(await swapButtons.count()).toBeGreaterThan(0)
    await expect(swapButtons.first()).toContainText(/^.+ for .+[+\-−]?\d+\.\d pts$/s)

    // Try a swap: the page reports the change from optimal.
    await swapCard.getByRole('button', { disabled: false }).first().click()
    await expect(page.getByText('Your XI · 1 change from optimal')).toBeVisible()
    await expect(page.getByText(/This swap: [+-]?\d+\.\d pts/)).toBeVisible()
    await expect(card(page, 'Batting order')).toContainText('Go back to optimal')

    // Compare my XI vs the optimal one.
    const testCard = analysis(page).getByText('Test your XI against the optimal').locator('xpath=ancestor::div[contains(@class,"border")][1]')
    const cmpRes = page.waitForResponse((r) => r.url().endsWith('/api/compare'))
    await page.getByRole('button', { name: 'Run against Australia' }).click()
    const c = await cmpRes
    expect(c.status()).toBe(200)
    await expect(testCard.getByText(/^Yours \d+\.\d%$/)).toBeVisible()
    await expect(testCard.getByText(/^Optimal \d+\.\d%$/)).toBeVisible()
    await expect(testCard.getByText(/95% interval/)).toBeVisible()
    await expect(testCard.getByRole('img', { name: /Estimate .*95% interval/ })).toBeVisible()

    // Back to optimal restores the XI and the plan.
    await page.getByRole('button', { name: 'Back to optimal' }).click()
    await expect(page.getByText('Optimal XI', { exact: true })).toBeVisible()
    await expect(card(page, 'Batting order').locator('ol > li')).toHaveCount(11)

    // Changing the context makes the result stale.
    await chooseOption(page, 'Pitch', 'Balanced')
    await expect(page.getByText('win chance appears after optimising')).toBeVisible()
  })

  test('format switch to ODI clears the squad and lists ODI teams (or none)', async ({ page }) => {
    await loadTeam(page, 'India', { trigger: 'Load a team squad' })
    await page.getByRole('radiogroup', { name: 'Format' }).getByRole('radio', { name: 'ODI' }).click()
    await expect(page.getByText('No squad loaded')).toBeVisible()
    // The list may already be cached (the match-context panel shares it), so ask the API directly.
    const teams = (await (await page.request.get('/api/teams?format=odi&gender=male&limit=200')).json()) as unknown[]
    await page.getByRole('button', { name: 'Load a team squad' }).click()
    const dlg = page.getByRole('dialog', { name: 'Choose a team' })
    // The filter keeps the text from the earlier load ("India"); clear it to see the whole list.
    const filter = dlg.getByRole('textbox', { name: 'Filter teams' })
    if (await filter.inputValue()) await dlg.getByRole('button', { name: 'Clear' }).click()
    if (teams.length === 0) await expect(dlg.getByText('No teams found')).toBeVisible()
    else await expect(dlg.getByRole('button').filter({ hasText: /matches · \d+ players/ })).toHaveCount(teams.length)
    await expect(dlg.locator('.shimmer')).toHaveCount(0)
  })

  // Regression: this returned 500 before the backend audit (artifact cache fix).
  test('backend: the profile of a well-known T20 bowler loads', async ({ request }) => {
    const res = await request.get('/api/player/JJ%20Bumrah?format=t20&gender=male')
    expect(res.status()).toBe(200)
  })

  test('adding a player by name with too few players cannot be optimised', async ({ page }) => {
    const box = page.getByRole('combobox').first()
    await addByName(page, box, 'Rohit Sharma', /Rohit Sharma/)
    await expect(page.getByText('Custom squad')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Pick the optimal XI' })).toBeDisabled()
  })
})
