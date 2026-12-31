import { describe, expect, it } from 'vitest'
import { FORMATS, FORMAT_LABEL, formatDate, mcInterval, num, pct, signed } from './format'

describe('pct', () => {
  it('formats a proportion as a percentage', () => {
    expect(pct(0.5)).toBe('50.0%')
    expect(pct(0.12345, 2)).toBe('12.35%')
    expect(pct(1, 0)).toBe('100%')
  })
  it('rounds halves up, whatever their binary form', () => {
    expect(pct(0.7685)).toBe('76.9%')
    expect(pct(0.8457)).toBe('84.6%')
    expect(pct(0.76849)).toBe('76.8%')
    expect(pct(0)).toBe('0.0%')
  })
  it('shows a dash for missing values', () => {
    expect(pct(null)).toBe('—')
    expect(pct(undefined)).toBe('—')
    expect(pct(Number.NaN)).toBe('—')
  })
})

describe('num', () => {
  it('rounds to the given digits', () => {
    expect(num(3.14159)).toBe('3.1')
    expect(num(3.14159, 3)).toBe('3.142')
    expect(num(0)).toBe('0.0')
  })
  it('shows a dash for missing values', () => {
    expect(num(null)).toBe('—')
    expect(num(Number.NaN)).toBe('—')
  })
})

describe('signed', () => {
  it('adds a plus sign to positive values only', () => {
    expect(signed(1.234)).toBe('+1.2')
    expect(signed(-1.25, 2, ' pts')).toBe('-1.25 pts')
    expect(signed(0)).toBe('0.0')
  })
  it('never shows "-0.0" for values that round to zero', () => {
    expect(signed(-0.04)).toBe('0.0')
    expect(signed(-0.0001, 2, ' pts')).toBe('0.00 pts')
    expect(signed(0.04)).toBe('0.0')
  })
})

describe('mcInterval', () => {
  it('is centred on p and narrows with n', () => {
    const [lo, hi] = mcInterval(0.5, 5000)
    expect((lo + hi) / 2).toBeCloseTo(0.5, 10)
    expect(hi - lo).toBeCloseTo(2 * 1.96 * Math.sqrt(0.25 / 5000), 10)
    const [lo2, hi2] = mcInterval(0.5, 50000)
    expect(hi2 - lo2).toBeLessThan(hi - lo)
  })
  it('stays inside [0, 1]', () => {
    expect(mcInterval(0, 100)).toEqual([0, 0])
    expect(mcInterval(1, 100)).toEqual([1, 1])
    const [lo, hi] = mcInterval(0.001, 10)
    expect(lo).toBeGreaterThanOrEqual(0)
    expect(hi).toBeLessThanOrEqual(1)
  })
  it('does not divide by zero', () => {
    const [lo, hi] = mcInterval(0.5, 0)
    expect(Number.isFinite(lo) && Number.isFinite(hi)).toBe(true)
  })
})

describe('formatDate', () => {
  it('formats ISO dates and passes through garbage', () => {
    expect(formatDate('2026-03-05')).toMatch(/2026/)
    expect(formatDate('not a date')).toBe('not a date')
  })
})

describe('formats', () => {
  it('labels every format', () => {
    for (const f of FORMATS) expect(FORMAT_LABEL[f]).toBeTruthy()
  })
})
