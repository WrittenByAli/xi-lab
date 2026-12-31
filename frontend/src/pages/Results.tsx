import { useEffect, useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { motion } from 'framer-motion'
import { ChevronLeft, ChevronRight, RefreshCw } from 'lucide-react'
import clsx from 'clsx'
import PageHeader from '../components/ui/PageHeader'
import Segmented from '../components/ui/Segmented'
import Toggle from '../components/ui/Toggle'
import Skeleton from '../components/ui/Skeleton'
import Notice, { EmptyState, apiErrorText } from '../components/ui/Notice'
import { CountUp, Reveal } from '../components/ui/motion'
import { CalibrationChart, RankedBars, TableToggle } from '../components/charts/Charts'
import { api } from '../lib/api'
import type { ConfidentPicksSummary, PredictionRecord } from '../lib/api'
import { useGender } from '../lib/genderContext'
import { FORMATS, FORMAT_LABEL, formatDate } from '../lib/format'

const FORMAT_OPTIONS = FORMATS.map((f) => ({ value: f, label: FORMAT_LABEL[f] }))
const PAGE = 12
type Outcome = 'all' | 'correct' | 'missed' | 'pending'

/* Readable names for the ball model's feature columns. Unknown names fall
   back to the column name with spaces. */
const FEATURE_LABEL: Record<string, string> = {
  venue_id: 'Venue',
  score_before: 'Score so far',
  over: 'Over',
  legal_balls_before: 'Balls bowled so far',
  rrr_before: 'Required run rate',
  wkts_before: 'Wickets down',
  innings: 'Innings',
  target: 'Target',
  bowl_dot_pct_wtd: "Bowler's dot-ball %",
  bat_sr_powerplay_wtd: "Batter's powerplay SR",
  bat_boundary_pct_wtd: "Batter's boundary %",
  bowl_econ_wtd: "Bowler's economy",
  bat_dot_pct_wtd: "Batter's dot-ball %",
  bat_avg_wtd: "Batter's average",
  bat_sr_middle_wtd: "Batter's middle-overs SR",
  bowl_econ_death_wtd: "Bowler's death economy",
  bat_sr_death_wtd: "Batter's death-overs SR",
  bat_sr_wtd: "Batter's strike rate",
  bowl_sr_wtd: "Bowler's strike rate",
  bowl_econ_powerplay_wtd: "Bowler's powerplay economy",
  bowl_econ_middle_wtd: "Bowler's middle-overs economy",
  form_bat_sr: "Batter's recent form (SR)",
}
const featureLabel = (f: string) => FEATURE_LABEL[f] ?? f.replace(/_/g, ' ')

interface BallSplit {
  log_loss?: number
  accuracy?: number
  n_samples?: number
  per_class?: Record<string, { precision: number; recall: number; f1: number; support: number }>
  feature_importance_top20?: { feature: string; gain: number }[]
}

function Tile({
  label,
  value,
  fmt,
  baseline,
  good,
  help,
}: {
  label: string
  value: number | null | undefined
  fmt: (v: number) => string
  baseline?: string
  good?: boolean | null
  help: string
}) {
  return (
    <div className="flex flex-col justify-between rounded-[4px] border border-rule bg-card p-4 sm:p-5" title={help}>
      <div className="eyebrow">{label}</div>
      <div className="mt-3 font-display text-[38px] leading-none tnum sm:text-[44px]">
        {value == null ? <span className="text-ink-4">—</span> : <CountUp value={value} format={fmt} />}
      </div>
      <div className={clsx('mt-2 text-[12px]', good == null ? 'text-ink-3' : good ? 'text-pitch' : 'text-oxblood')}>{baseline ?? help}</div>
    </div>
  )
}

function FirmCalls({ cp, format }: { cp: ConfidentPicksSummary | null; format: string }) {
  const h = cp?.holdout_2026
  if (!cp || cp.cutoff == null || !h) {
    return (
      <Notice tone="info" className="mt-6" title={`No firm calls for ${FORMAT_LABEL[format]}`}>
        The model names a winner only when it can show those calls are right at least 80% of the time. There are too few recent{' '}
        {FORMAT_LABEL[format]} matches to show that, so it gives probabilities only.
      </Notice>
    )
  }
  const pc = (v: number) => `${(v * 100).toFixed(1)}%`
  return (
    <div className="mt-6 grid gap-5 rounded-[4px] border-2 border-ink bg-card p-5 sm:grid-cols-[auto_1fr] sm:items-center sm:gap-8 sm:p-6" data-testid="confident-picks">
      <div>
        <div className="eyebrow">Firm calls · accuracy</div>
        <div className="mt-2 font-display text-[56px] leading-none tnum text-pitch sm:text-[72px]">
          <CountUp value={h.accuracy * 100} format={(v) => `${v.toFixed(1)}%`} />
        </div>
        <div className="mt-2 text-[12px] text-ink-3 tnum">
          95% CI {pc(h.accuracy_ci95[0])}–{pc(h.accuracy_ci95[1])}
        </div>
      </div>
      <div className="text-[13px] leading-relaxed text-ink-2">
        <p>
          The model names a winner only when it is at least <b className="tnum">{Math.round(cp.cutoff * 100)}%</b> sure. On the unseen 2026
          matches that happened in <b className="tnum">{h.n.toLocaleString()}</b> of {h.n_holdout.toLocaleString()} ({Math.round(h.coverage * 100)}%), and
          it was right in <b className="tnum">{pc(h.accuracy)}</b> of them. Across every match it was right {pc(h.all_matches_accuracy)} of the time; the rest
          are shown as too close to call.
        </p>
        <p className="mt-2 text-[12px] text-ink-3">
          The cut-off was chosen on 2023–25 matches only: the lowest one where 2025's firm calls were at least 80% right even at the bottom of their 95%
          interval. The current model was then scored once on 2026. An earlier version had been scored on the same matches, so this is a second look at them.
        </p>
      </div>
    </div>
  )
}

export default function Results() {
  const { gender } = useGender()
  const [format, setFormat] = useState<string>('t20')
  const [outcome, setOutcome] = useState<Outcome>('all')
  const [page, setPage] = useState(0)
  const [live, setLive] = useState(true)
  const [selected, setSelected] = useState<string | null>(null)

  const metrics = useQuery({ queryKey: ['results', format, gender], queryFn: () => api.getResults(format, gender) })
  const all = useQuery({ queryKey: ['results-all', format, gender], queryFn: () => api.getAllMetrics(format, gender) })
  const preds = useQuery({
    queryKey: ['live', format, 500],
    queryFn: () => api.getLive(format, 500),
    refetchInterval: live ? 60_000 : false,
  })
  const stats = useQuery({ queryKey: ['live-stats', format], queryFn: () => api.getLiveStats(format), refetchInterval: live ? 60_000 : false })

  useEffect(() => {
    setPage(0)
    setSelected(null)
  }, [format, outcome])

  useEffect(() => {
    if (window.location.hash === '#live') document.getElementById('live')?.scrollIntoView({ behavior: 'smooth' })
  }, [])

  const m = metrics.data
  const trained = (m?.test_matches ?? 0) > 0
  const calibration = (m?.calibration ?? []).map((c) => ({ predicted: c.predicted_mean, actual: c.actual_mean, count: c.count }))
  const ability = (all.data?.ability ?? null) as Record<string, unknown> | null
  const ball = (all.data?.ball ?? null) as { val?: BallSplit; test?: BallSplit } | null
  const ballTest = ball?.test ?? ball?.val
  const importance = ballTest?.feature_importance_top20 ?? []
  const totalGain = importance.reduce((s, f) => s + f.gain, 0)

  const filtered = useMemo(() => {
    const r: PredictionRecord[] = preds.data ?? []
    if (outcome === 'correct') return r.filter((p) => p.correct === true)
    if (outcome === 'missed') return r.filter((p) => p.correct === false)
    if (outcome === 'pending') return r.filter((p) => p.correct == null)
    return r
  }, [preds.data, outcome])
  const pages = Math.max(1, Math.ceil(filtered.length / PAGE))
  const rows = filtered.slice(page * PAGE, page * PAGE + PAGE)
  const sel = filtered.find((p) => p.match_id === selected) ?? null

  return (
    <div>
      <PageHeader
        index="06"
        kicker="Results & Live"
        title="Keeping score on ourselves."
        description="How the model has done on matches it never saw in training, how well its probabilities are calibrated, what drives the ball-by-ball model, and the live record of predictions."
      >
        <Segmented options={FORMAT_OPTIONS} value={format as (typeof FORMATS)[number]} onChange={setFormat} label="Format" />
      </PageHeader>

      {metrics.isError && <Notice tone="error" className="mb-6">{apiErrorText(metrics.error, 'Could not load results.')}</Notice>}

      {/* Metrics */}
      <section aria-label="Backtest metrics">
        {metrics.isLoading ? (
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
            {Array.from({ length: 5 }).map((_, i) => (
              <Skeleton key={i} className="h-32" />
            ))}
          </div>
        ) : metrics.isError ? null : !trained ? (
          <Notice tone="info" title={`No ${FORMAT_LABEL[format]} backtest yet`}>
            There is no evaluation file for {gender === 'female' ? "women's" : "men's"} {FORMAT_LABEL[format]}. See <code className="stat text-[12px]">docs/EXPERIMENTS.md</code> for how the match model is trained and scored.
          </Notice>
        ) : (
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
            <Tile label="Test matches" value={m!.test_matches} fmt={(v) => Math.round(v).toLocaleString()} help="Held-out matches scored" />
            <Tile
              label="Accuracy"
              value={m!.accuracy != null ? m!.accuracy * 100 : null}
              fmt={(v) => `${v.toFixed(1)}%`}
              baseline={
                m!.accuracy == null
                  ? undefined
                  : m!.accuracy_ci95
                    ? `${((m!.accuracy - 0.5) * 100).toFixed(1)} pts over a coin toss · 95% CI ${(m!.accuracy_ci95[0] * 100).toFixed(1)}–${(m!.accuracy_ci95[1] * 100).toFixed(1)}%`
                    : `${((m!.accuracy - 0.5) * 100).toFixed(1)} pts over a coin toss`
              }
              good={m!.accuracy != null ? m!.accuracy > 0.5 : null}
              help="Share of matches where the favourite won"
            />
            <Tile
              label="Brier score"
              value={m!.brier_score}
              fmt={(v) => v.toFixed(4)}
              baseline={m!.brier_score != null ? `${(0.25 - m!.brier_score).toFixed(4)} better than 0.2500` : undefined}
              good={m!.brier_score != null ? m!.brier_score < 0.25 : null}
              help="Mean squared error of the probabilities; lower is better"
            />
            <Tile
              label="Log loss"
              value={m!.log_loss}
              fmt={(v) => v.toFixed(4)}
              baseline={m!.log_loss != null ? `${(0.6931 - m!.log_loss).toFixed(4)} better than 0.6931` : undefined}
              good={m!.log_loss != null ? m!.log_loss < 0.6931 : null}
              help="Penalises confident misses; lower is better"
            />
            {/* Kelly ROI was removed: it assumed even-money odds, so it measured nothing real. */}
            <Tile
              label="Balanced accuracy"
              value={m!.balanced_accuracy != null ? m!.balanced_accuracy * 100 : null}
              fmt={(v) => `${v.toFixed(1)}%`}
              baseline={m!.ece != null ? `Calibration error (ECE) ${m!.ece.toFixed(3)}` : undefined}
              good={m!.balanced_accuracy != null ? m!.balanced_accuracy > 0.5 : null}
              help="Mean of per-class recall"
            />
          </div>
        )}
        {trained && (m!.test_period || m!.model_version) && (
          <p className="mt-3 text-[12px] leading-relaxed text-ink-3">
            {m!.test_period && <>Test period: {m!.test_period}. </>}
            {m!.model_version && <>Model {m!.model_version}. </>}
            Scored once, after the model was frozen.{' '}
            {m!.serving_trained_through && (
              <>
                Forecasts now use the same model refitted on matches up to {m!.serving_trained_through}. That version has seen the
                test period, so it has no score on it.{' '}
              </>
            )}
            Not betting advice.
          </p>
        )}
        {trained && m!.confident_picks !== undefined && <FirmCalls cp={m!.confident_picks} format={format} />}
      </section>

      {/* Holds the space the firm calls and subset tables will take, so the live record below
          does not render high and then get pushed down when the metrics arrive. */}
      {metrics.isLoading && <div aria-hidden className="min-h-[100svh]" />}

      {trained && (m!.subsets || m!.confidence_table) && (
        <section className="mt-8 grid gap-6 lg:grid-cols-2" aria-label="Where the model works">
          {m!.subsets && (
            <div className="min-w-0 rounded-[4px] border border-rule bg-card p-5">
              <h2 className="font-display text-[22px] leading-none">By competition</h2>
              <p className="mb-3 mt-1 text-[12px] text-ink-3">Accuracy on the same held-out matches, split by type. Small groups are noisy.</p>
              <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Accuracy by competition">
                <table className="w-full text-[12px] tnum">
                  <thead>
                    <tr className="border-b border-rule text-left text-ink-3">
                      <th className="py-1.5 font-medium">Subset</th>
                      <th className="text-right font-medium">Matches</th>
                      <th className="text-right font-medium">Accuracy</th>
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(m!.subsets)
                      .filter(([, v]) => v && typeof v.accuracy === 'number' && v.n >= 20)
                      .sort((a, b) => b[1].n - a[1].n)
                      .map(([k, v]) => (
                        <tr key={k} className="border-b border-rule/60">
                          <td className="py-1.5">{k.replace(/_/g, ' ')}</td>
                          <td className="text-right">{v.n.toLocaleString()}</td>
                          <td className="text-right">{(v.accuracy * 100).toFixed(1)}%</td>
                        </tr>
                      ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
          {m!.confidence_table && (
            <div className="min-w-0 rounded-[4px] border border-rule bg-card p-5">
              <h2 className="font-display text-[22px] leading-none">By confidence</h2>
              <p className="mb-3 mt-1 text-[12px] text-ink-3">Accuracy when the favourite's probability is at least the threshold, and how many matches that covers.</p>
              <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Accuracy by confidence">
                <table className="w-full text-[12px] tnum">
                  <thead>
                    <tr className="border-b border-rule text-left text-ink-3">
                      <th className="py-1.5 font-medium">At least</th>
                      <th className="text-right font-medium">Coverage</th>
                      <th className="text-right font-medium">Accuracy</th>
                    </tr>
                  </thead>
                  <tbody>
                    {m!.confidence_table.map((c) => (
                      <tr key={c.min_confidence} className="border-b border-rule/60">
                        <td className="py-1.5">{(c.min_confidence * 100).toFixed(0)}%</td>
                        <td className="text-right">{(c.coverage * 100).toFixed(0)}% · {c.n.toLocaleString()}</td>
                        <td className="text-right">{(c.accuracy * 100).toFixed(1)}%</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </section>
      )}

      {/* Calibration + feature impact */}
      {trained && (
        <section className="mt-10 grid gap-6 lg:grid-cols-[1.25fr_1fr]">
          <Reveal className="min-w-0 rounded-[4px] border border-rule bg-card p-5 sm:p-6">
            <div className="mb-1 flex items-end justify-between">
              <h2 className="font-display text-[26px] leading-none">Calibration</h2>
              <span className="eyebrow">{FORMAT_LABEL[format]}</span>
            </div>
            <p className="mb-2 text-[13px] text-ink-3">When the model says 70%, does that side win 70% of the time? Dots on the dashed line mean yes.</p>
            {calibration.length ? (
              <>
                <CalibrationChart data={calibration} />
                <TableToggle>
                  <table className="w-full text-[12px] tnum">
                    <thead>
                      <tr className="border-b border-rule text-left text-ink-3">
                        <th className="py-1.5 font-medium">Bin</th>
                        <th className="font-medium">Predicted</th>
                        <th className="font-medium">Actual</th>
                        <th className="text-right font-medium">Matches</th>
                      </tr>
                    </thead>
                    <tbody>
                      {m!.calibration.map((c) => (
                        <tr key={c.bin_center} className="border-b border-rule/60">
                          <td className="py-1.5">{(c.bin_center * 100).toFixed(0)}%</td>
                          <td>{(c.predicted_mean * 100).toFixed(1)}%</td>
                          <td>{(c.actual_mean * 100).toFixed(1)}%</td>
                          <td className="text-right">{c.count.toLocaleString()}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </TableToggle>
              </>
            ) : (
              <EmptyState title="No calibration bins" />
            )}
          </Reveal>

          <Reveal delay={0.08} className="min-w-0 rounded-[4px] border border-rule bg-card p-5 sm:p-6">
            <div className="mb-1 flex items-end justify-between">
              <h2 className="font-display text-[26px] leading-none">Feature impact</h2>
              <span className="eyebrow">Ball model</span>
            </div>
            <p className="mb-5 text-[13px] text-ink-3">Share of the LightGBM model's total split gain, per input. Larger means the model leans on it more.</p>
            {all.isLoading ? (
              <Skeleton className="h-72" />
            ) : importance.length ? (
              <RankedBars
                items={importance.map((f) => ({ label: featureLabel(f.feature), value: f.gain / (totalGain || 1), note: f.feature }))}
                valueFormat={(v) => `${(v * 100).toFixed(1)}%`}
                color="bg-oxblood"
                limit={10}
              />
            ) : (
              <EmptyState title="Not available">Train the ball model for this format.</EmptyState>
            )}
          </Reveal>
        </section>
      )}

      {/* Model quality */}
      {(ability || ballTest) && (
        <section className="mt-6 grid gap-6 lg:grid-cols-[1fr_1.25fr]">
          <Reveal className="min-w-0 rounded-[4px] border border-rule bg-card p-5 sm:p-6">
            <h2 className="font-display text-[24px] leading-none">Ability model</h2>
            <p className="mb-4 mt-1 text-[13px] text-ink-3">How well each rating tracks what players went on to do in the validation season.</p>
            {ability ? (
              <dl className="divide-y divide-rule">
                {[
                  ['Players rated', ability.n_players, 0],
                  ['Bat rating vs strike rate (r)', ability.bat_rating_vs_sr_corr, 3],
                  ['Bat rating vs average (r)', ability.bat_rating_vs_avg_corr, 3],
                  ['Bowl rating vs economy (r)', ability.bowl_rating_vs_econ_corr, 3],
                  ['Bowl rating vs bowling SR (r)', ability.bowl_rating_vs_sr_corr, 3],
                  ['Shrinkage prior (balls)', ability.prior_n, 0],
                ]
                  .filter(([, v]) => typeof v === 'number')
                  .map(([k, v, d]) => (
                    <div key={k as string} className="flex items-center justify-between py-2 text-[13px]">
                      <dt className="text-ink-2">{k as string}</dt>
                      <dd className="stat text-ink">{(d as number) === 0 ? Math.round(v as number).toLocaleString() : (v as number).toFixed(d as number)}</dd>
                    </div>
                  ))}
                {typeof ability.train_end === 'string' && (
                  <div className="flex items-center justify-between py-2 text-[13px]">
                    <dt className="text-ink-2">Trained up to</dt>
                    <dd className="stat text-ink">{String(ability.train_end)}</dd>
                  </div>
                )}
              </dl>
            ) : (
              <p className="text-[13px] text-ink-3">Not available for this format.</p>
            )}
          </Reveal>

          <Reveal delay={0.08} className="min-w-0 rounded-[4px] border border-rule bg-card p-5 sm:p-6">
            <h2 className="font-display text-[24px] leading-none">Ball outcome model</h2>
            <p className="mb-4 mt-1 text-[13px] text-ink-3">
              Test split: log loss <span className="stat text-ink">{ballTest?.log_loss?.toFixed(4) ?? '—'}</span> · accuracy{' '}
              <span className="stat text-ink">{ballTest?.accuracy != null ? `${(ballTest.accuracy * 100).toFixed(1)}%` : '—'}</span> on{' '}
              <span className="stat text-ink">{ballTest?.n_samples?.toLocaleString() ?? '—'}</span> balls.
            </p>
            {ballTest?.per_class ? (
              <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Per-outcome scores">
                <table className="w-full min-w-[420px] text-[12px] tnum">
                  <thead>
                    <tr className="border-b border-ink text-left text-[11px] uppercase tracking-[0.1em] text-ink-3">
                      <th className="py-2 font-medium">Outcome</th>
                      <th className="font-medium">Precision</th>
                      <th className="font-medium">Recall</th>
                      <th className="text-right font-medium">Balls</th>
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(ballTest.per_class).map(([k, v]) => (
                      <tr key={k} className="border-b border-rule">
                        <td className="py-1.5 text-ink">{k === 'dot' ? 'Dot' : /^\d$/.test(k) ? `${k} run${k === '1' ? '' : 's'}` : k[0].toUpperCase() + k.slice(1)}</td>
                        <td>{(v.precision * 100).toFixed(1)}%</td>
                        <td>
                          <span className="inline-flex w-full items-center gap-2">
                            <span className="w-11">{(v.recall * 100).toFixed(1)}%</span>
                            <span className="h-[5px] flex-1 rounded-full bg-paper-3">
                              <span className="block h-full rounded-full bg-ink-2" style={{ width: `${v.recall * 100}%` }} />
                            </span>
                          </span>
                        </td>
                        <td className="text-right text-ink-2">{v.support.toLocaleString()}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <p className="mt-2 text-[11px] text-ink-3">
                  The model is used for its probabilities in simulation, not for picking a single outcome, so low recall on rare outcomes is expected.
                </p>
              </div>
            ) : (
              <p className="text-[13px] text-ink-3">Per-outcome scores not available.</p>
            )}
          </Reveal>
        </section>
      )}

      {/* Live */}
      <section id="live" className="mt-14 scroll-mt-24">
        <div className="mb-4 flex flex-wrap items-end justify-between gap-4 border-b border-ink pb-3">
          <div>
            <div className="eyebrow mb-1.5">Live tracking</div>
            <h2 className="font-display text-[30px] leading-none sm:text-[34px]">Prediction log</h2>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <span className="text-[12px] text-ink-3 tnum">
              {stats.data
                ? stats.data.total
                  ? `${stats.data.total} logged · ${stats.data.resolved ?? 0} settled${stats.data.accuracy != null ? ` · ${(stats.data.accuracy * 100).toFixed(1)}% correct` : ''}`
                  : 'Nothing logged yet'
                : ''}
            </span>
            <Toggle checked={live} onChange={setLive} label="Auto-refresh every minute" />
            <button
              type="button"
              onClick={() => {
                preds.refetch()
                stats.refetch()
              }}
              className="rounded-[3px] border border-rule p-1.5 text-ink-2 hover:text-ink cursor-pointer"
              aria-label="Refresh now"
            >
              <RefreshCw className={clsx('h-3.5 w-3.5', preds.isFetching && 'animate-spin')} />
            </button>
          </div>
        </div>

        {preds.isLoading ? (
          <Skeleton className="h-64" />
        ) : preds.isError ? (
          <Notice tone="error">{apiErrorText(preds.error, 'Could not load the prediction log.')}</Notice>
        ) : (preds.data ?? []).length === 0 ? (
          <div className="rounded-[4px] border border-dashed border-rule-strong">
            <EmptyState title="The log is empty">
              Predictions are added with <code className="stat text-[12px]">ml/optimize/record_result.py</code> before a match and settled after it. This page refreshes on its own and never shows sample data.
            </EmptyState>
          </div>
        ) : (
          <div className="grid gap-6 lg:grid-cols-[1.6fr_1fr]">
            <div className="min-w-0">
              <Segmented
                size="sm"
                className="mb-3"
                label="Filter by outcome"
                options={[
                  { value: 'all', label: 'All' },
                  { value: 'correct', label: 'Correct' },
                  { value: 'missed', label: 'Missed' },
                  { value: 'pending', label: 'Awaiting' },
                ]}
                value={outcome}
                onChange={setOutcome}
              />
              <div className="overflow-x-auto rounded-[4px] border border-rule" tabIndex={0} role="region" aria-label="Prediction log table">
                <table className="w-full min-w-[560px] text-[13px] tnum">
                  <thead className="bg-paper-2">
                    <tr className="text-left text-[11px] uppercase tracking-[0.1em] text-ink-3">
                      <th className="px-3 py-2.5 font-medium">Date</th>
                      <th className="py-2.5 font-medium">Match</th>
                      <th className="py-2.5 text-right font-medium">P(team 1)</th>
                      <th className="py-2.5 font-medium pl-4">Winner</th>
                      <th className="px-3 py-2.5 text-right font-medium">Result</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((p) => (
                      <tr
                        key={p.match_id}
                        onClick={() => setSelected(p.match_id)}
                        className={clsx('cursor-pointer border-t border-rule', selected === p.match_id ? 'bg-oxblood-soft' : 'hover:bg-card')}
                      >
                        <td className="px-3 py-2 text-ink-3">{formatDate(p.date)}</td>
                        <td className="py-2 text-ink">
                          {p.team1} <span className="text-ink-4">v</span> {p.team2}
                        </td>
                        <td className="py-2 text-right">{(p.predicted_wp * 100).toFixed(1)}%</td>
                        <td className="py-2 pl-4 text-ink-2">{p.actual_winner ?? '—'}</td>
                        <td className={clsx('px-3 py-2 text-right', p.correct == null ? 'text-ink-3' : p.correct ? 'text-pitch' : 'text-oxblood')}>
                          {p.correct == null ? 'Awaiting' : p.correct ? 'Correct' : 'Missed'}
                        </td>
                      </tr>
                    ))}
                    {rows.length === 0 && (
                      <tr>
                        <td colSpan={5} className="px-3 py-8 text-center text-ink-3">
                          No predictions match this filter.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
              {pages > 1 && (
                <div className="mt-3 flex items-center justify-end gap-2 text-[12px] text-ink-2">
                  <button type="button" className="rounded p-1 hover:bg-paper-2 disabled:opacity-40 cursor-pointer" disabled={page === 0} onClick={() => setPage((x) => x - 1)} aria-label="Previous page">
                    <ChevronLeft className="h-4 w-4" />
                  </button>
                  <span className="tnum">
                    Page {page + 1} of {pages}
                  </span>
                  <button type="button" className="rounded p-1 hover:bg-paper-2 disabled:opacity-40 cursor-pointer" disabled={page >= pages - 1} onClick={() => setPage((x) => x + 1)} aria-label="Next page">
                    <ChevronRight className="h-4 w-4" />
                  </button>
                </div>
              )}
            </div>
            <aside className="rounded-[4px] border border-rule bg-card p-5" aria-live="polite">
              {sel ? (
                <motion.div key={sel.match_id} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }}>
                  <div className="eyebrow mb-1">{formatDate(sel.date)}</div>
                  <h3 className="font-display text-[26px] leading-tight">
                    {sel.team1} <span className="italic text-ink-3 text-[0.7em]">vs</span> {sel.team2}
                  </h3>
                  <div className="mt-5 grid grid-cols-2 gap-4">
                    <div>
                      <div className="eyebrow text-[10px]">{sel.team1}</div>
                      <div className="font-display text-[36px] leading-none tnum">{(sel.predicted_wp * 100).toFixed(0)}%</div>
                    </div>
                    <div className="text-right">
                      <div className="eyebrow text-[10px]">{sel.team2}</div>
                      <div className="font-display text-[36px] leading-none tnum">{((1 - sel.predicted_wp) * 100).toFixed(0)}%</div>
                    </div>
                  </div>
                  <div className="mt-3 flex h-2 gap-[2px]">
                    <div className="h-full rounded-l-[2px] bg-team-a" style={{ width: `${sel.predicted_wp * 100}%` }} />
                    <div className="h-full flex-1 rounded-r-[2px] bg-team-b" />
                  </div>
                  <div className="mt-5 border-t border-rule pt-3 text-[13px] text-ink-2">
                    {sel.actual_winner ? (
                      <>
                        Won by <b className="text-ink">{sel.actual_winner}</b>.{' '}
                        <span className={sel.correct ? 'text-pitch' : 'text-oxblood'}>{sel.correct ? 'The model had them as favourites.' : 'The model favoured the other side.'}</span>
                      </>
                    ) : (
                      'Result not recorded yet.'
                    )}
                  </div>
                  <div className="stat mt-3 text-[11px] text-ink-4">match {sel.match_id}</div>
                </motion.div>
              ) : (
                <EmptyState title="Select a match" className="py-8">
                  Choose a row to see the prediction against the result.
                </EmptyState>
              )}
            </aside>
          </div>
        )}
      </section>
    </div>
  )
}
