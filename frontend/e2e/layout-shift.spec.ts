import { test, expect } from './fixtures'

/**
 * Layout stability on a slow first load. Regressions this guards:
 * - the footer rendered near the top while a page's code loaded, then jumped down;
 * - the home headline reflowed when Newsreader replaced its fallback font;
 * - on Results, the live record rendered high and was pushed down when the metrics arrived.
 * Network and CPU are throttled through the Chrome DevTools protocol, as Lighthouse does.
 */
for (const path of ['/', '/results']) {
  test(`${path}: cumulative layout shift stays under 0.1 on a slow load`, async ({ page, context, diag }) => {
    void diag
    const cdp = await context.newCDPSession(page)
    await cdp.send('Network.emulateNetworkConditions', {
      offline: false,
      latency: 150,
      downloadThroughput: 1.6e6 / 8,
      uploadThroughput: 750e3 / 8,
    })
    await cdp.send('Emulation.setCPUThrottlingRate', { rate: 4 })
    await page.addInitScript(() => {
      const w = window as unknown as { __cls: number }
      w.__cls = 0
      new PerformanceObserver((list) => {
        for (const e of list.getEntries() as unknown as { value: number; hadRecentInput: boolean }[])
          if (!e.hadRecentInput) w.__cls += e.value
      }).observe({ type: 'layout-shift', buffered: true })
    })
    await page.goto(path, { waitUntil: 'networkidle' })
    await page.waitForTimeout(2500)
    const cls = await page.evaluate(() => (window as unknown as { __cls: number }).__cls)
    expect(cls).toBeLessThan(0.1)
  })
}
