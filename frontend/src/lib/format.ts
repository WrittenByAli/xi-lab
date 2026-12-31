export function pct(v: number | null | undefined, digits = 1): string {
  if (v == null || Number.isNaN(v)) return '—'
  // toFixed alone prints 0.7685 as 76.8%, because 76.85 is stored just below itself.
  const scaled = Number((v * 10 ** (digits + 2)).toPrecision(12))
  return `${(Math.round(scaled) / 10 ** digits).toFixed(digits)}%`
}

export function num(v: number | null | undefined, digits = 1): string {
  if (v == null || Number.isNaN(v)) return '—'
  return v.toFixed(digits)
}

export function signed(v: number, digits = 1, suffix = ''): string {
  // Values that round to zero print as an unsigned zero, never "-0.0".
  const s = v.toFixed(digits)
  if (Number(s) === 0) return `${(0).toFixed(digits)}${suffix}`
  return `${v > 0 ? '+' : ''}${s}${suffix}`
}

/** 95% normal-approximation interval for a proportion estimated from n
 *  independent Monte Carlo draws. */
export function mcInterval(p: number, n: number): [number, number] {
  const se = Math.sqrt(Math.max(p * (1 - p), 0) / Math.max(n, 1))
  return [Math.max(0, p - 1.96 * se), Math.min(1, p + 1.96 * se)]
}

export function formatDate(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })
}

export const FORMATS = ['t20', 'odi', 'test'] as const
export type Format = (typeof FORMATS)[number]

export const FORMAT_LABEL: Record<string, string> = { t20: 'T20', odi: 'ODI', test: 'Test' }
