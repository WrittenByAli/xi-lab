import { Link } from 'react-router-dom'
import { useQueries, useQuery } from '@tanstack/react-query'
import { motion } from 'framer-motion'
import { ArrowRight, ArrowUpRight } from 'lucide-react'
import { api } from '../lib/api'
import { useGender } from '../lib/genderContext'
import { FORMATS, FORMAT_LABEL, formatDate } from '../lib/format'
import { GroundArt } from '../components/cricket/Ground'
import { CalibrationChart } from '../components/charts/Charts'
import { AnimatedHeading, CountUp, EASE, Reveal, Stagger, StaggerItem } from '../components/ui/motion'
import { buttonClasses } from '../components/ui/Button'
import Skeleton from '../components/ui/Skeleton'
import { EmptyState } from '../components/ui/Notice'

const SHORTCUTS = [
  { to: '/squad', index: '02', title: 'XI Builder', text: 'Load a squad, let the optimiser pick the XI, then move players on and off the field yourself.' },
  { to: '/simulate', index: '03', title: 'Match Simulator', text: 'Put two XIs against each other and simulate the match thousands of times, ball by ball.' },
  { to: '/players', index: '04', title: 'Players', text: 'Search the register or browse a squad: ratings, career numbers and phase-by-phase form.' },
  { to: '/compare', index: '05', title: 'Compare', text: 'Two versions of an XI against one opponent, with a paired confidence interval.' },
  { to: '/results', index: '06', title: 'Results & Live', text: 'Backtest accuracy, Brier score, calibration and the live prediction log.' },
]

function SectionHead({ kicker, title, action }: { kicker: string; title: string; action?: React.ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-x-4 gap-y-2 border-b border-ink pb-3">
      <div>
        <div className="eyebrow mb-1.5">{kicker}</div>
        <h2 className="font-display text-[28px] sm:text-[34px] leading-none">{title}</h2>
      </div>
      {action}
    </div>
  )
}

function TextLink({ to, children }: { to: string; children: React.ReactNode }) {
  return (
    <Link to={to} className="group inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap text-[13px] font-medium text-ink hover:text-oxblood">
      {children}
      <ArrowRight className="h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5" />
    </Link>
  )
}

export default function Dashboard() {
  const { gender } = useGender()
  const health = useQuery({ queryKey: ['health'], queryFn: api.health, retry: 0 })
  const results = useQueries({
    queries: FORMATS.map((f) => ({ queryKey: ['results', f, gender], queryFn: () => api.getResults(f, gender) })),
  })
  const teams = useQuery({ queryKey: ['teams', 't20', gender, 8], queryFn: () => api.listTeams('t20', gender, 8) })
  const live = useQuery({ queryKey: ['live', 't20', 6], queryFn: () => api.getLive('t20', 6) })
  const liveStats = useQuery({ queryKey: ['live-stats', 't20'], queryFn: () => api.getLiveStats('t20') })

  const t20 = results[0].data
  // Firm-call accuracy leads: it is what the app's named winners achieved on unseen matches.
  // Overall accuracy sits next to it, so the smaller number is never hidden.
  const firm = t20?.confident_picks?.cutoff != null ? t20.confident_picks.holdout_2026 ?? null : null
  const apiUp = health.data?.status === 'ok'
  const calibration = (t20?.calibration ?? []).map((c) => ({ predicted: c.predicted_mean, actual: c.actual_mean, count: c.count }))
  const genderWord = gender === 'female' ? "women's" : "men's"

  return (
    <div>
      {/* Hero */}
      <section className="grid items-center gap-10 pt-10 pb-14 lg:grid-cols-[1.1fr_1fr] lg:gap-16 lg:pt-16 lg:pb-20">
        <div>
          <motion.div className="eyebrow mb-5 flex items-center gap-3" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 0.6 }}>
            <span className="text-oxblood">XI-Lab</span>
            <span className="h-px w-8 bg-rule-strong" />
            <span>Cricket selection engine</span>
          </motion.div>
          <AnimatedHeading text="The numbers behind the game." className="font-display text-[52px] leading-[0.98] sm:text-[72px] lg:text-[84px] text-ink" />
          <motion.p
            className="mt-6 max-w-xl text-[16px] leading-relaxed text-ink-2 sm:text-[17px]"
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.7, delay: 0.35, ease: EASE }}
          >
            XI-Lab reads every ball in the Cricsheet archive, rates each player, and simulates matches to find the eleven with the best chance of winning. It also shows how often it has been right.
          </motion.p>
          <motion.div className="mt-8 flex flex-wrap gap-3" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 0.6, delay: 0.5 }}>
            <Link to="/squad" className={buttonClasses('primary', 'lg')}>
              Build an XI <ArrowRight className="h-4 w-4" />
            </Link>
            <Link to="/simulate" className={buttonClasses('secondary', 'lg')}>
              Simulate a match
            </Link>
          </motion.div>
        </div>
        <motion.figure
          // The 3D stadium takes this place when it is up (index.css, .has-stage).
          className="ground-art relative"
          initial={{ opacity: 0, scale: 0.97 }}
          animate={{ opacity: 1, scale: 1 }}
          transition={{ duration: 1.1, ease: EASE, delay: 0.15 }}
        >
          <GroundArt className="w-full max-w-[560px] mx-auto" />
          <figcaption className="mt-3 text-center text-[11px] text-ink-3">The ground as the XI Builder draws it: square, pitch and the 30-yard circle.</figcaption>
        </motion.figure>
      </section>

      {/* Model health */}
      <section className="pb-16">
        <SectionHead
          kicker="Model health"
          title="How the model is doing"
          action={
            <span className="flex shrink-0 items-center gap-2 whitespace-nowrap text-[12px] text-ink-2">
              <span className={`h-2 w-2 rounded-full ${health.isLoading ? 'bg-rule-strong' : apiUp ? 'bg-pitch' : 'bg-oxblood'}`} />
              {health.isLoading ? 'Checking API' : apiUp ? `API online · v${health.data?.version}` : 'API offline'}
            </span>
          }
        />
        <Stagger className="grid gap-x-8 gap-y-2 sm:grid-cols-2 lg:grid-cols-4">
          <StaggerItem>
            <Metric
              label={`T20 firm calls (${genderWord})`}
              value={firm ? firm.accuracy * 100 : null}
              fmt={(v) => `${v.toFixed(1)}%`}
              sub={firm ? `Right when it names a winner, which it did in ${Math.round(firm.coverage * 100)}% of held-out matches` : 'No firm calls for this format'}
              loading={results[0].isLoading}
            />
          </StaggerItem>
          <StaggerItem>
            <Metric
              label={`T20 accuracy (${genderWord})`}
              value={t20?.accuracy != null ? t20.accuracy * 100 : null}
              fmt={(v) => `${v.toFixed(1)}%`}
              sub={t20?.test_matches ? `Across all ${t20.test_matches.toLocaleString()} held-out matches the model never trained on; a coin toss gets 50%` : 'Picks the winner, against 50% for a coin toss'}
              loading={results[0].isLoading}
            />
          </StaggerItem>
          <StaggerItem>
            <Metric label="Brier score" value={t20?.brier_score ?? null} fmt={(v) => v.toFixed(4)} sub="Lower is better; 0.2500 for always saying 50%" loading={results[0].isLoading} />
          </StaggerItem>
          <StaggerItem>
            <Metric label="Live predictions" value={liveStats.data?.total ?? null} fmt={(v) => Math.round(v).toLocaleString()} sub={liveStats.data?.accuracy != null ? `${(liveStats.data.accuracy * 100).toFixed(1)}% correct so far` : 'None recorded yet'} loading={liveStats.isLoading} />
          </StaggerItem>
        </Stagger>

        {/* Formats */}
        <Reveal className="mt-10 grid gap-px overflow-hidden rounded-[4px] border border-rule bg-rule sm:grid-cols-3">
          {FORMATS.map((f, i) => {
            const r = results[i]
            const trained = (r.data?.test_matches ?? 0) > 0
            return (
              <div key={f} className="bg-card p-5">
                <div className="flex items-baseline justify-between">
                  <span className="font-display text-[26px]">{FORMAT_LABEL[f]}</span>
                  <span className={`eyebrow ${trained ? 'text-pitch' : r.isError ? 'text-oxblood' : 'text-ink-3'}`}>
                    {r.isLoading ? '…' : trained ? 'Backtested' : r.isError ? 'Unavailable' : 'Not trained'}
                  </span>
                </div>
                <div className="mt-3 text-[13px] text-ink-2">
                  {r.isLoading ? (
                    <Skeleton className="h-4 w-40" />
                  ) : trained ? (
                    <>
                      <span className="tnum">{(r.data!.accuracy! * 100).toFixed(1)}%</span> accuracy on <span className="tnum">{r.data!.test_matches.toLocaleString()}</span> matches
                    </>
                  ) : r.isError ? (
                    'Could not load the backtest results from the API.'
                  ) : (
                    `No backtest file for ${genderWord} ${FORMAT_LABEL[f]} yet. Run the training pipeline for this format.`
                  )}
                </div>
              </div>
            )
          })}
        </Reveal>
      </section>

      {/* Backtest + predictions */}
      <section className="grid gap-12 pb-16 lg:grid-cols-[1.2fr_1fr]">
        <Reveal className="min-w-0">
          <SectionHead kicker="Backtesting snapshot" title="Does 60% mean 60%?" action={<TextLink to="/results">Full results</TextLink>} />
          {results[0].isLoading ? (
            <Skeleton className="h-72" />
          ) : calibration.length ? (
            <>
              <CalibrationChart data={calibration} height={300} />
              <p className="mt-2 text-[13px] leading-relaxed text-ink-3">
                Each dot is a group of T20 matches with a similar predicted win chance. Dots near the dashed line mean the stated chances held up. Bigger dots hold more matches.
              </p>
            </>
          ) : (
            <EmptyState title="No calibration data yet">Run the backtest for T20 to fill this chart.</EmptyState>
          )}
        </Reveal>

        <Reveal delay={0.1} className="min-w-0">
          <SectionHead kicker="Recent predictions" title="On the record" action={<TextLink to="/results#live">Live log</TextLink>} />
          {live.isLoading ? (
            <div className="space-y-3">
              {Array.from({ length: 4 }).map((_, i) => (
                <Skeleton key={i} className="h-12" />
              ))}
            </div>
          ) : live.data && live.data.length > 0 ? (
            <ul className="divide-y divide-rule border-b border-rule">
              {live.data.map((p) => (
                <li key={p.match_id} className="grid grid-cols-[1fr_auto] items-center gap-4 py-3">
                  <div className="min-w-0">
                    <div className="truncate text-[14px] text-ink">
                      {p.team1} <span className="text-ink-4">v</span> {p.team2}
                    </div>
                    <div className="text-[12px] text-ink-3">{formatDate(p.date)}</div>
                  </div>
                  <div className="text-right">
                    <div className="stat text-[14px]">{(p.predicted_wp * 100).toFixed(0)}%</div>
                    <div className={`text-[11px] ${p.correct == null ? 'text-ink-3' : p.correct ? 'text-pitch' : 'text-oxblood'}`}>
                      {p.correct == null ? 'Awaiting result' : p.correct ? 'Correct' : 'Missed'}
                    </div>
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <div className="rounded-[4px] border border-dashed border-rule-strong px-6 py-10 text-center">
              <div className="font-display text-[22px]">Nothing recorded yet</div>
              <p className="mx-auto mt-2 max-w-sm text-[13px] leading-relaxed text-ink-3">
                Predictions appear here once a match is logged with <code className="stat text-[12px] text-ink-2">ml/optimize/record_result.py</code>. XI-Lab never fills this list with sample data.
              </p>
            </div>
          )}
        </Reveal>
      </section>

      {/* Teams in the data */}
      <section className="pb-16">
        <SectionHead kicker={`Player data · ${genderWord} T20`} title="Most active sides" action={<TextLink to="/players">Browse players</TextLink>} />
        {teams.isLoading ? (
          <Skeleton className="h-28" />
        ) : teams.data && teams.data.length ? (
          <Stagger className="grid grid-cols-2 gap-x-8 sm:grid-cols-4" gap={0.04}>
            {teams.data.map((t) => (
              <StaggerItem key={t.team}>
                <Link to={`/players?team=${encodeURIComponent(t.team)}`} className="group flex items-baseline justify-between gap-3 border-b border-rule py-3 hover:border-ink">
                  <span className="truncate text-[15px] text-ink group-hover:text-oxblood">{t.team}</span>
                  <span className="stat shrink-0 text-[12px] text-ink-3">
                    <CountUp value={t.recent_matches} /> m
                  </span>
                </Link>
              </StaggerItem>
            ))}
          </Stagger>
        ) : (
          <EmptyState title="No team data">The API returned no teams for this format.</EmptyState>
        )}
        <p className="mt-3 text-[12px] text-ink-3">Matches played in the last twelve months of data.</p>
      </section>

      {/* Shortcuts */}
      <section>
        <SectionHead kicker="Where to next" title="The workbench" />
        <Stagger className="grid gap-px overflow-hidden rounded-[4px] border border-rule bg-rule sm:grid-cols-2 lg:grid-cols-5">
          {SHORTCUTS.map((s) => (
            <StaggerItem key={s.to} className="bg-card">
              <Link to={s.to} data-tilt className="group relative flex h-full flex-col p-5 transition-colors hover:bg-paper-2/60">
                <div className="flex items-center justify-between">
                  <span className="stat text-[11px] text-oxblood">{s.index}</span>
                  <ArrowUpRight className="h-4 w-4 text-ink-4 transition-all group-hover:-translate-y-0.5 group-hover:translate-x-0.5 group-hover:text-ink" />
                </div>
                <div className="mt-6 font-display text-[24px] leading-tight">{s.title}</div>
                <p className="mt-2 text-[13px] leading-relaxed text-ink-3">{s.text}</p>
              </Link>
            </StaggerItem>
          ))}
        </Stagger>
      </section>
    </div>
  )
}

function Metric({
  label,
  value,
  fmt,
  sub,
  loading,
}: {
  label: string
  value: number | null
  fmt: (v: number) => string
  sub: string
  loading?: boolean
}) {
  return (
    <div className="border-t border-ink py-4">
      <div className="eyebrow">{label}</div>
      <div className="mt-3 font-display text-[44px] leading-none tnum sm:text-[52px]">
        {loading ? <Skeleton className="h-11 w-28" /> : value == null ? <span className="text-ink-4">—</span> : <CountUp value={value} format={fmt} />}
      </div>
      <div className="mt-2 text-[12px] leading-snug text-ink-3">{sub}</div>
    </div>
  )
}
