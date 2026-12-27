import { useEffect, useRef, useState } from 'react'
import { motion } from 'framer-motion'
import clsx from 'clsx'
import { EASE } from '../ui/motion'

/** Measures an element's width so a chart can draw in real pixels and keep
 *  its text legible at every screen size. */
function useWidth<T extends HTMLElement>(fallback: number) {
  const ref = useRef<T>(null)
  const [w, setW] = useState(fallback)
  useEffect(() => {
    const el = ref.current
    if (!el) return
    const ro = new ResizeObserver(([e]) => setW(Math.max(240, Math.round(e.contentRect.width))))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  return [ref, w] as const
}

/* -------------------------------------------------------------------------- */
/* Calibration                                                                */
/* -------------------------------------------------------------------------- */

export interface CalPoint {
  predicted: number // 0..1
  actual: number // 0..1
  count: number
}

/** Reliability diagram: predicted win chance against observed win rate,
 *  one dot per bin, dot area proportional to the matches in it. */
export function CalibrationChart({ data, height = 420 }: { data: CalPoint[]; height?: number }) {
  const [hover, setHover] = useState<number | null>(null)
  const W = 520
  const H = 400
  const m = { t: 16, r: 16, b: 44, l: 48 }
  const iw = W - m.l - m.r
  const ih = H - m.t - m.b
  const x = (v: number) => m.l + v * iw
  const y = (v: number) => m.t + (1 - v) * ih
  const maxN = Math.max(1, ...data.map((d) => d.count))
  const r = (n: number) => 4 + Math.sqrt(n / maxN) * 10
  const ticks = [0, 0.25, 0.5, 0.75, 1]
  const h = hover != null ? data[hover] : null

  return (
    <div className="relative mx-auto w-full" style={{ maxWidth: (height * 520) / 400 }}>
      <svg viewBox={`0 0 ${W} ${H}`} className="block h-auto w-full" style={{ maxHeight: height }} role="img" aria-label="Calibration plot of predicted against actual win rate">
        {ticks.map((t) => (
          <g key={t}>
            <line x1={x(0)} x2={x(1)} y1={y(t)} y2={y(t)} stroke="var(--color-rule)" strokeWidth="1" />
            <text x={m.l - 10} y={y(t) + 4} textAnchor="end" className="fill-ink-3 stat" fontSize="11">
              {t * 100}%
            </text>
            <text x={x(t)} y={H - m.b + 18} textAnchor="middle" className="fill-ink-3 stat" fontSize="11">
              {t * 100}%
            </text>
          </g>
        ))}
        <text x={m.l + iw / 2} y={H - 6} textAnchor="middle" className="fill-ink-3" fontSize="11">
          Predicted win chance
        </text>
        <text transform={`translate(12 ${m.t + ih / 2}) rotate(-90)`} textAnchor="middle" className="fill-ink-3" fontSize="11">
          Actual win rate
        </text>
        <motion.line
          x1={x(0)}
          y1={y(0)}
          x2={x(1)}
          y2={y(1)}
          stroke="var(--color-ink-3)"
          strokeWidth="1.2"
          strokeDasharray="5 5"
          initial={{ pathLength: 0 }}
          animate={{ pathLength: 1 }}
          transition={{ duration: 1, ease: EASE }}
        />
        <text
          x={x(0.8)}
          y={y(0.8) - 7}
          textAnchor="middle"
          className="fill-ink-3"
          fontSize="10.5"
          transform={`rotate(${(-Math.atan(ih / iw) * 180) / Math.PI} ${x(0.8)} ${y(0.8) - 7})`}
        >
          perfect calibration
        </text>
        {data.map((d, i) => (
          <g key={i} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)} onFocus={() => setHover(i)} onBlur={() => setHover(null)} tabIndex={0}>
            <circle cx={x(d.predicted)} cy={y(d.actual)} r={Math.max(14, r(d.count) + 4)} fill="transparent" />
            <motion.circle
              cx={x(d.predicted)}
              cy={y(d.actual)}
              fill="var(--color-oxblood)"
              fillOpacity={hover === i ? 1 : 0.85}
              stroke="var(--color-card)"
              strokeWidth="2"
              initial={{ r: 0 }}
              animate={{ r: r(d.count) }}
              transition={{ duration: 0.6, ease: EASE, delay: 0.3 + i * 0.05 }}
            />
          </g>
        ))}
      </svg>
      {h && (
        <div
          className="pointer-events-none absolute rounded-[3px] border border-rule bg-card px-3 py-2 text-[12px] shadow-sm"
          style={{ left: `${(x(h.predicted) / W) * 100}%`, top: `${(y(h.actual) / H) * 100}%`, transform: 'translate(-50%, calc(-100% - 14px))' }}
        >
          <div className="tnum text-ink">
            Predicted <b>{(h.predicted * 100).toFixed(1)}%</b> · won <b>{(h.actual * 100).toFixed(1)}%</b>
          </div>
          <div className="text-ink-3 tnum">{h.count.toLocaleString()} matches</div>
        </div>
      )}
    </div>
  )
}

/* -------------------------------------------------------------------------- */
/* Win probability split                                                       */
/* -------------------------------------------------------------------------- */

export function ProbabilitySplit({
  a,
  b,
  tie = 0,
  labelA,
  labelB,
  height = 'h-3',
}: {
  a: number
  b: number
  tie?: number
  labelA: string
  labelB: string
  height?: string
}) {
  const total = a + b + tie || 1
  return (
    <div>
      <div className={clsx('flex w-full gap-[2px] overflow-hidden rounded-[2px]', height)} role="img" aria-label={`${labelA} ${(a * 100).toFixed(1)}%, ${labelB} ${(b * 100).toFixed(1)}%`}>
        <motion.div className="h-full bg-team-a" initial={{ width: '50%' }} animate={{ width: `${(a / total) * 100}%` }} transition={{ duration: 0.9, ease: EASE }} />
        {tie > 0 && (
          <motion.div className="h-full bg-rule-strong" initial={{ width: 0 }} animate={{ width: `${(tie / total) * 100}%` }} transition={{ duration: 0.9, ease: EASE }} />
        )}
        <motion.div className="h-full flex-1 bg-team-b" />
      </div>
    </div>
  )
}

/* -------------------------------------------------------------------------- */
/* Score ranges                                                               */
/* -------------------------------------------------------------------------- */

export interface ScoreRow {
  label: string
  color: string // CSS colour
  q10: number
  median: number
  mean: number
  q90: number
  std: number
}

/** One row per team on a shared runs axis: the 10th–90th percentile band,
 *  the median as a tick and the mean as a dot. Only summary numbers come
 *  back from the simulator, so this shows those and nothing invented. */
export function ScoreRangePlot({ rows }: { rows: ScoreRow[] }) {
  const [hover, setHover] = useState<number | null>(null)
  const lo = Math.min(...rows.map((r) => r.q10))
  const hi = Math.max(...rows.map((r) => r.q90))
  const pad = Math.max(10, (hi - lo) * 0.15)
  const min = Math.floor((lo - pad) / 10) * 10
  const max = Math.ceil((hi + pad) / 10) * 10
  const [ref, W] = useWidth<HTMLDivElement>(640)
  const narrow = W < 480
  const rowH = narrow ? 64 : 54
  const m = { l: narrow ? 8 : 120, r: 28, t: narrow ? 22 : 10, b: 30 }
  const H = m.t + rows.length * rowH + m.b
  const x = (v: number) => m.l + ((v - min) / (max - min || 1)) * (W - m.l - m.r)
  const step = (max - min) / (narrow ? 3 : 5) >= 20 ? (narrow && (max - min) > 80 ? 40 : 20) : 10
  const ticks: number[] = []
  for (let t = Math.ceil(min / step) * step; t <= max; t += step) ticks.push(t)

  return (
    <div ref={ref} className="w-full min-w-0">
    <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} className="block max-w-full" role="img" aria-label="Projected score ranges">
      {ticks.map((t) => (
        <g key={t}>
          <line x1={x(t)} x2={x(t)} y1={m.t} y2={H - m.b} stroke="var(--color-rule)" strokeWidth="1" />
          <text x={x(t)} y={H - m.b + 18} textAnchor="middle" fontSize="11" className="fill-ink-3 stat">
            {t}
          </text>
        </g>
      ))}
      {rows.map((r, i) => {
        const cy = m.t + i * rowH + rowH / 2
        return (
          <g key={r.label} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
            <rect x={0} y={cy - rowH / 2} width={W} height={rowH} fill={hover === i ? 'var(--color-paper-2)' : 'transparent'} opacity="0.6" />
            <text x={narrow ? m.l : 0} y={narrow ? cy - 16 : cy + 4} fontSize="13" className="fill-ink" fontWeight={500}>
              {!narrow && r.label.length > 16 ? r.label.slice(0, 15) + '…' : r.label}
            </text>
            <motion.rect
              y={cy - 7}
              height={14}
              rx={2}
              fill={r.color}
              fillOpacity={0.22}
              initial={{ x: x(r.median), width: 0 }}
              animate={{ x: x(r.q10), width: x(r.q90) - x(r.q10) }}
              transition={{ duration: 0.8, ease: EASE, delay: i * 0.1 }}
            />
            <line x1={x(r.median)} x2={x(r.median)} y1={cy - 11} y2={cy + 11} stroke={r.color} strokeWidth="2" />
            <motion.circle cx={x(r.mean)} cy={cy} r={5} fill={r.color} stroke="var(--color-card)" strokeWidth="2" initial={{ scale: 0 }} animate={{ scale: 1 }} transition={{ delay: 0.5 + i * 0.1 }} />
            <text x={x(r.q10) - 6} y={cy + 4} textAnchor="end" fontSize="11" className="fill-ink-3 stat">
              {r.q10.toFixed(0)}
            </text>
            <text x={x(r.q90) + 6} y={cy + 4} fontSize="11" className="fill-ink-3 stat">
              {r.q90.toFixed(0)}
            </text>
            {hover === i && (
              <text x={narrow ? W - m.r : x(r.mean)} y={cy - 15} textAnchor={narrow ? 'end' : 'middle'} fontSize="11" className="fill-ink stat">
                mean {r.mean.toFixed(1)} · median {r.median.toFixed(0)} · sd {r.std.toFixed(1)}
              </text>
            )}
          </g>
        )
      })}
    </svg>
    </div>
  )
}

/* -------------------------------------------------------------------------- */
/* Interval around zero                                                       */
/* -------------------------------------------------------------------------- */

/** Point estimate with a 95% interval on an axis centred on zero. */
export function IntervalPlot({
  estimate,
  lower,
  upper,
  leftLabel,
  rightLabel,
  format = (v: number) => `${v > 0 ? '+' : ''}${(v * 100).toFixed(1)} pts`,
}: {
  estimate: number
  lower: number
  upper: number
  leftLabel: string
  rightLabel: string
  format?: (v: number) => string
}) {
  const span = Math.max(Math.abs(lower), Math.abs(upper), 0.02) * 1.25
  const [ref, W] = useWidth<HTMLDivElement>(640)
  const H = 92
  const x = (v: number) => 24 + ((v + span) / (2 * span)) * (W - 48)
  const crossesZero = lower <= 0 && upper >= 0
  const color = crossesZero ? 'var(--color-ink-3)' : estimate > 0 ? 'var(--color-pitch)' : 'var(--color-oxblood)'
  return (
    <div ref={ref} className="w-full min-w-0">
    <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} className="block max-w-full" role="img" aria-label={`Estimate ${format(estimate)}, 95% interval ${format(lower)} to ${format(upper)}`}>
      <line x1={24} x2={W - 24} y1={40} y2={40} stroke="var(--color-rule)" strokeWidth="1" />
      <line x1={x(0)} x2={x(0)} y1={16} y2={64} stroke="var(--color-ink)" strokeWidth="1" />
      <text x={x(0)} y={12} textAnchor="middle" fontSize="10.5" className="fill-ink-3">
        no difference
      </text>
      <motion.line
        y1={40}
        y2={40}
        stroke={color}
        strokeWidth="6"
        strokeLinecap="round"
        initial={{ x1: x(0), x2: x(0) }}
        animate={{ x1: x(lower), x2: x(upper) }}
        transition={{ duration: 0.8, ease: EASE }}
        opacity={0.35}
      />
      <motion.circle cy={40} r={7} fill={color} stroke="var(--color-card)" strokeWidth="2" initial={{ cx: x(0) }} animate={{ cx: x(estimate) }} transition={{ duration: 0.8, ease: EASE }} />
      {x(upper) - x(lower) < 90 ? (
        <text x={(x(lower) + x(upper)) / 2} y={66} textAnchor="middle" fontSize="11" className="fill-ink-3 stat">
          {format(lower)} to {format(upper)}
        </text>
      ) : (
        <>
          <text x={x(lower)} y={66} textAnchor="middle" fontSize="11" className="fill-ink-3 stat">
            {format(lower)}
          </text>
          <text x={x(upper)} y={66} textAnchor="middle" fontSize="11" className="fill-ink-3 stat">
            {format(upper)}
          </text>
        </>
      )}
      <text x={24} y={86} fontSize="11" className="fill-ink-3">
        ← {leftLabel}
      </text>
      <text x={W - 24} y={86} textAnchor="end" fontSize="11" className="fill-ink-3">
        {rightLabel} →
      </text>
    </svg>
    </div>
  )
}

/* -------------------------------------------------------------------------- */
/* Ranked bars                                                                 */
/* -------------------------------------------------------------------------- */

export function RankedBars({
  items,
  valueFormat = (v) => v.toLocaleString(),
  color = 'bg-ink',
  limit = 12,
}: {
  items: { label: string; value: number; note?: string }[]
  valueFormat?: (v: number) => string
  color?: string
  limit?: number
}) {
  const shown = items.slice(0, limit)
  const max = Math.max(...shown.map((i) => Math.abs(i.value)), 1e-9)
  return (
    <ol className="space-y-2.5">
      {shown.map((it, i) => (
        <li key={it.label} className="group grid grid-cols-[1.5rem_minmax(0,9rem)_1fr_auto] sm:grid-cols-[1.5rem_minmax(0,13rem)_1fr_5.5rem] items-center gap-3" title={it.note}>
          <span className="stat text-[11px] text-ink-3 text-right">{i + 1}</span>
          <span className="truncate text-[13px] text-ink-2 group-hover:text-ink">{it.label}</span>
          <div className="h-[6px] rounded-full bg-paper-3">
            <motion.div
              className={clsx('h-full rounded-full', color)}
              initial={{ width: 0 }}
              whileInView={{ width: `${(Math.abs(it.value) / max) * 100}%` }}
              viewport={{ once: true }}
              transition={{ duration: 0.7, ease: EASE, delay: i * 0.04 }}
            />
          </div>
          <span className="stat text-right text-[12px] text-ink-2">{valueFormat(it.value)}</span>
        </li>
      ))}
    </ol>
  )
}

/** Small "show as table" disclosure used under charts. */
export function TableToggle({ children, label = 'Show the numbers' }: { children: React.ReactNode; label?: string }) {
  const [open, setOpen] = useState(false)
  return (
    <div className="mt-3">
      <button type="button" className="text-[12px] text-ink-3 underline decoration-rule-strong underline-offset-2 hover:text-ink cursor-pointer" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        {open ? 'Hide the numbers' : label}
      </button>
      {open && (
        <div className="mt-3 overflow-x-auto" tabIndex={0} role="region" aria-label="Chart data table">
          {children}
        </div>
      )}
    </div>
  )
}
