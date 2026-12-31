import { useEffect, useMemo, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { Copy, GitCompareArrows, Loader2 } from 'lucide-react'
import clsx from 'clsx'
import PageHeader from '../components/ui/PageHeader'
import Button from '../components/ui/Button'
import Segmented from '../components/ui/Segmented'
import Skeleton from '../components/ui/Skeleton'
import Notice, { EmptyState, apiErrorText } from '../components/ui/Notice'
import { CountUp, EASE } from '../components/ui/motion'
import MatchContextPanel from '../components/cricket/MatchContextPanel'
import TeamPanel from '../components/cricket/TeamPanel'
import { IntervalPlot } from '../components/charts/Charts'
import { useGender } from '../lib/genderContext'
import { api } from '../lib/api'
import type { CompareResponse, PitchCondition, PlayerIn } from '../lib/api'
import { addPlayerWithProfile, composition } from '../lib/players'
import { FORMATS, FORMAT_LABEL, signed } from '../lib/format'
import { modelVerdict } from '../lib/verdict'

const FORMAT_OPTIONS = FORMATS.map((f) => ({ value: f, label: FORMAT_LABEL[f] }))
const N_SIMS = 10000

function mean(xs: number[]): number | null {
  return xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : null
}
function topMean(xs: number[], n: number): number | null {
  return mean([...xs].sort((a, b) => b - a).slice(0, n))
}

/** Rows for the side-by-side table. Everything is derived from the two
 *  XIs as entered; nothing here comes from the simulator. */
function profileRows(a: PlayerIn[], b: PlayerIn[]) {
  const ca = composition(a)
  const cb = composition(b)
  const rows: { label: string; a: number | null; b: number | null; digits: number; higherBetter: boolean | null; note?: string; domain?: [number, number] }[] = [
    { label: 'Top-6 batting rating', a: topMean(a.map((p) => p.bat_rating), 6), b: topMean(b.map((p) => p.bat_rating), 6), digits: 1, higherBetter: true, note: 'Mean of the six best batting ratings' },
    { label: 'Best-5 bowling rating', a: topMean(a.map((p) => p.bowl_rating), 5), b: topMean(b.map((p) => p.bowl_rating), 5), digits: 1, higherBetter: true, note: 'Mean of the five best bowling ratings (closer to 0 is better)', domain: [-50, 0] },
    { label: 'Bowling options', a: ca.bowlingOptions, b: cb.bowlingOptions, digits: 0, higherBetter: null },
    { label: 'Batters', a: ca.bat, b: cb.bat, digits: 0, higherBetter: null },
    { label: 'Bowlers', a: ca.bowl, b: cb.bowl, digits: 0, higherBetter: null },
    { label: 'All-rounders', a: ca.allround, b: cb.allround, digits: 0, higherBetter: null },
    { label: 'Keepers', a: ca.keeper, b: cb.keeper, digits: 0, higherBetter: null },
  ]
  return rows
}

export default function Compare() {
  const { gender } = useGender()
  const [format, setFormat] = useState<string>('t20')
  const [teamA, setTeamA] = useState<PlayerIn[]>([])
  const [teamB, setTeamB] = useState<PlayerIn[]>([])
  const [opponent, setOpponent] = useState<PlayerIn[]>([])
  const [nameA, setNameA] = useState<string | null>(null)
  const [nameB, setNameB] = useState<string | null>(null)
  const [nameOpp, setNameOpp] = useState<string | null>(null)
  const [venue, setVenue] = useState<string | null>(null)
  const [pitchCondition, setPitchCondition] = useState<PitchCondition>('auto')
  const [result, setResult] = useState<CompareResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    setTeamA([])
    setTeamB([])
    setOpponent([])
    setNameA(null)
    setNameB(null)
    setNameOpp(null)
    setResult(null)
  }, [format, gender])

  useEffect(() => setResult(null), [teamA, teamB, opponent, venue, pitchCondition])

  const canCompare = teamA.length === 11 && teamB.length === 11 && opponent.length === 11
  const idsA = useMemo(() => new Set(teamA.map((p) => p.player_id)), [teamA])
  const idsB = useMemo(() => new Set(teamB.map((p) => p.player_id)), [teamB])
  const onlyA = teamA.filter((p) => !idsB.has(p.player_id))
  const onlyB = teamB.filter((p) => !idsA.has(p.player_id))
  const labelA = nameA ? `A · ${nameA}` : 'Variant A'
  const labelB = nameB ? `B · ${nameB}` : 'Variant B'
  const oppLabel = nameOpp ?? 'the opponent'
  const rows = profileRows(teamA, teamB)

  const runCompare = async () => {
    if (!canCompare) return
    setLoading(true)
    setError('')
    try {
      setResult(
        await api.compare(
          teamA,
          teamB,
          opponent,
          format,
          gender,
          { venue, pitchCondition, team1Name: nameA ?? nameB, team2Name: nameOpp },
          N_SIMS,
        ),
      )
    } catch (e) {
      setError(apiErrorText(e, 'The comparison failed.'))
    }
    setLoading(false)
  }

  const crosses = result ? result.ci_lower <= 0 && result.ci_upper >= 0 : false

  return (
    <div>
      <PageHeader
        index="05"
        kicker="Compare"
        title="One change, measured."
        description="Build two versions of an XI and face both against the same opponent. The simulator uses the same random draws for each, so the difference in win chance comes with an honest confidence interval."
      >
        <Segmented options={FORMAT_OPTIONS} value={format as (typeof FORMATS)[number]} onChange={setFormat} label="Format" />
      </PageHeader>

      <MatchContextPanel
        className="mb-6"
        format={format}
        gender={gender}
        showOpponent={false}
        showToss={false}
        venue={venue}
        onVenueChange={setVenue}
        pitchCondition={pitchCondition}
        onPitchChange={setPitchCondition}
      />

      <div className="grid items-start gap-4 md:grid-cols-2 xl:grid-cols-3">
        <TeamPanel
          label="XI variant A"
          teamName={nameA}
          swatch="bg-team-a"
          team={teamA}
          format={format}
          gender={gender}
          onError={setError}
          highlightIds={teamB.length ? new Set(onlyA.map((p) => p.player_id)) : undefined}
          onAdd={(p) => teamA.length < 11 && addPlayerWithProfile(p, format, gender, setTeamA)}
          onRemove={(id) => setTeamA((prev) => prev.filter((p) => p.player_id !== id))}
          onLoad={(players, n) => {
            setTeamA(players)
            setNameA(n)
          }}
          onClear={() => {
            setTeamA([])
            setNameA(null)
          }}
          footer={
            teamA.length > 0 ? (
              <button
                type="button"
                className="inline-flex items-center gap-1.5 text-[12px] text-ink-2 hover:text-ink cursor-pointer"
                onClick={() => {
                  setTeamB(teamA)
                  setNameB(nameA)
                }}
                title="Start variant B from this XI, then change one or two players"
              >
                <Copy className="h-3.5 w-3.5" /> Copy to B
              </button>
            ) : undefined
          }
        />
        <TeamPanel
          label="XI variant B"
          teamName={nameB}
          swatch="bg-team-b"
          team={teamB}
          format={format}
          gender={gender}
          onError={setError}
          highlightIds={teamA.length ? new Set(onlyB.map((p) => p.player_id)) : undefined}
          onAdd={(p) => teamB.length < 11 && addPlayerWithProfile(p, format, gender, setTeamB)}
          onRemove={(id) => setTeamB((prev) => prev.filter((p) => p.player_id !== id))}
          onLoad={(players, n) => {
            setTeamB(players)
            setNameB(n)
          }}
          onClear={() => {
            setTeamB([])
            setNameB(null)
          }}
        />
        <div className="md:col-span-2 xl:col-span-1">
          <TeamPanel
            label="Opponent"
            teamName={nameOpp}
            swatch="bg-ink-3"
            team={opponent}
            format={format}
            gender={gender}
            onError={setError}
            onAdd={(p) => opponent.length < 11 && addPlayerWithProfile(p, format, gender, setOpponent)}
            onRemove={(id) => setOpponent((prev) => prev.filter((p) => p.player_id !== id))}
            onLoad={(players, n) => {
              setOpponent(players)
              setNameOpp(n)
            }}
            onClear={() => {
              setOpponent([])
              setNameOpp(null)
            }}
          />
        </div>
      </div>

      <div className="mt-6 flex flex-col items-center gap-2">
        <Button variant="accent" size="lg" onClick={runCompare} disabled={!canCompare || loading}>
          {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <GitCompareArrows className="h-4 w-4" />}
          {loading ? `Running ${N_SIMS.toLocaleString()} paired simulations…` : 'Compare the two XIs'}
        </Button>
        {!canCompare && <span className="text-[12px] text-ink-3">All three sides need exactly eleven players.</span>}
      </div>

      {error && <Notice tone="error" className="mt-6">{error}</Notice>}

      {/* Changes and make-up: available before simulating */}
      {teamA.length > 0 && teamB.length > 0 && (
        <section className="mt-12 grid gap-8 lg:grid-cols-[1fr_1.6fr]">
          <div>
            <div className="mb-4 border-b border-ink pb-2">
              <h3 className="font-display text-[26px] leading-none">What changes</h3>
            </div>
            {onlyA.length === 0 && onlyB.length === 0 ? (
              <p className="text-[13px] text-ink-3">The two XIs have the same players.</p>
            ) : (
              <div className="grid grid-cols-2 gap-6">
                <div>
                  <div className="eyebrow mb-2 text-pitch">In B, not A</div>
                  <ul className="space-y-1.5">
                    {onlyB.map((p) => (
                      <li key={p.player_id} className="text-[14px] text-ink">
                        <span className="mr-1.5 text-pitch">+</span>
                        {p.name}
                      </li>
                    ))}
                    {onlyB.length === 0 && <li className="text-[13px] text-ink-3">None</li>}
                  </ul>
                </div>
                <div>
                  <div className="eyebrow mb-2 text-oxblood">In A, not B</div>
                  <ul className="space-y-1.5">
                    {onlyA.map((p) => (
                      <li key={p.player_id} className="text-[14px] text-ink">
                        <span className="mr-1.5 text-oxblood">−</span>
                        {p.name}
                      </li>
                    ))}
                    {onlyA.length === 0 && <li className="text-[13px] text-ink-3">None</li>}
                  </ul>
                </div>
              </div>
            )}
          </div>

          <div className="min-w-0">
            <div className="mb-2 border-b border-ink pb-2">
              <h3 className="font-display text-[26px] leading-none">Side by side</h3>
            </div>
            <p className="mb-3 text-[12px] text-ink-3">Built from the ratings of the players as entered, before any simulation.</p>
            <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Side-by-side comparison table">
              <table className="w-full min-w-[520px] text-[13px]">
                <thead>
                  <tr className="text-left text-[11px] uppercase tracking-[0.12em] text-ink-3">
                    <th className="py-2 font-medium">Measure</th>
                    <th className="py-2 text-right font-medium">A</th>
                    <th className="w-[34%] py-2" aria-label="Comparison bars" />
                    <th className="py-2 font-medium">B</th>
                    <th className="py-2 text-right font-medium">Edge</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => {
                    const both = r.a != null && r.b != null
                    // Bowling ratings run from -50 (the unrated floor) up to 0, so they use
                    // that fixed range; other measures start from zero.
                    const lo = r.domain ? r.domain[0] : Math.min(r.a ?? 0, r.b ?? 0, 0)
                    const hi = r.domain ? r.domain[1] : Math.max(r.a ?? 0, r.b ?? 0, 1e-9)
                    const scale = (v: number) => Math.max(0, Math.min(100, ((v - lo) / (hi - lo || 1)) * 100))
                    const diff = both ? (r.b as number) - (r.a as number) : null
                    const edgeTone =
                      diff == null || r.higherBetter == null || Math.abs(diff) < 1e-9 ? 'text-ink-3' : diff > 0 === r.higherBetter ? 'text-pitch' : 'text-oxblood'
                    return (
                      <tr key={r.label} className="border-t border-rule" title={r.note}>
                        <td className="py-2.5 pr-3 text-ink">{r.label}</td>
                        <td className="stat py-2.5 text-right text-ink">{r.a != null ? r.a.toFixed(r.digits) : '—'}</td>
                        <td className="px-3 py-2.5">
                          <div className="flex items-center gap-1">
                            <div className="flex h-[6px] flex-1 justify-end rounded-full bg-paper-3">
                              <motion.div className="h-full rounded-full bg-team-a" initial={{ width: 0 }} animate={{ width: `${r.a != null ? scale(r.a) : 0}%` }} transition={{ duration: 0.6, ease: EASE }} />
                            </div>
                            <div className="h-[6px] flex-1 rounded-full bg-paper-3">
                              <motion.div className="h-full rounded-full bg-team-b" initial={{ width: 0 }} animate={{ width: `${r.b != null ? scale(r.b) : 0}%` }} transition={{ duration: 0.6, ease: EASE }} />
                            </div>
                          </div>
                        </td>
                        <td className="stat py-2.5 text-ink">{r.b != null ? r.b.toFixed(r.digits) : '—'}</td>
                        <td className={clsx('stat py-2.5 text-right', edgeTone)}>{diff == null ? '—' : signed(diff, r.digits)}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
            <p className="mt-2 text-[11px] text-ink-3">Edge is B minus A. Green where B is stronger on a measure with a clear better direction.</p>
          </div>
        </section>
      )}

      <section aria-live="polite" className="mt-12">
        <AnimatePresence mode="wait">
          {loading && !result ? (
            <motion.div key="l" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
              <Skeleton className="h-56" />
            </motion.div>
          ) : result ? (
            <motion.div key="r" initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.5, ease: EASE }} className="border-t-2 border-ink pt-6">
              <div className="eyebrow mb-6">Paired simulation · {N_SIMS.toLocaleString()} matches each against {oppLabel}</div>
              <div className="grid gap-8 sm:grid-cols-3 sm:items-end">
                <div>
                  <div className="eyebrow flex items-center gap-2">
                    <span className="h-2.5 w-2.5 rounded-full bg-team-a" /> {labelA}
                  </div>
                  <div className="mt-2 font-display text-[56px] leading-none tnum sm:text-[64px]">
                    <CountUp value={result.team_a_wp * 100} format={(v) => `${v.toFixed(1)}%`} />
                  </div>
                </div>
                <div className="sm:text-center">
                  <div className="eyebrow">Difference (A − B)</div>
                  <div className={clsx('mt-2 font-display text-[56px] leading-none tnum sm:text-[72px]', crosses ? 'text-ink-2' : result.delta_wp > 0 ? 'text-pitch' : 'text-oxblood')}>
                    <CountUp value={result.delta_wp * 100} format={(v) => signed(v, 1)} />
                  </div>
                  <div className="mt-1 text-[12px] text-ink-3">percentage points of win chance</div>
                </div>
                <div className="sm:text-right">
                  <div className="eyebrow flex items-center gap-2 sm:justify-end">
                    {labelB} <span className="h-2.5 w-2.5 rounded-full bg-team-b" />
                  </div>
                  <div className="mt-2 font-display text-[56px] leading-none tnum sm:text-[64px]">
                    <CountUp value={result.team_b_wp * 100} format={(v) => `${v.toFixed(1)}%`} />
                  </div>
                </div>
              </div>

              <div className="mt-8">
                <div className="mb-1 flex justify-between text-[12px] text-ink-3">
                  <span>95% confidence interval for the difference</span>
                  <span className="stat">
                    [{signed(result.ci_lower * 100, 1)}, {signed(result.ci_upper * 100, 1)}] pts
                  </span>
                </div>
                <IntervalPlot estimate={result.delta_wp} lower={result.ci_lower} upper={result.ci_upper} leftLabel="B better" rightLabel="A better" />
              </div>

              <Notice tone={crosses ? 'info' : 'caution'} title="What this means" className="mt-6">
                {crosses ? (
                  <>
                    The interval includes zero, so these {N_SIMS.toLocaleString()} simulations cannot separate the two XIs. Pick on other grounds, or change more than one player.
                  </>
                ) : result.delta_wp > 0 ? (
                  <>
                    {labelA} wins about {(result.delta_wp * 100).toFixed(1)} more matches in every hundred against {oppLabel}, and the whole interval sits above zero.
                  </>
                ) : (
                  <>
                    {labelB} wins about {(Math.abs(result.delta_wp) * 100).toFixed(1)} more matches in every hundred against {oppLabel}, and the whole interval sits below zero.
                  </>
                )}{' '}
                The interval covers simulation noise only, not errors in the player ratings themselves.
              </Notice>

              {result.model_team_a && result.model_team_b && result.model_delta_wp != null && (
                <div className="mt-6 border-t border-rule pt-4" data-testid="model-compare">
                  <div className="eyebrow mb-2">Second opinion · calibrated match model</div>
                  <p className="text-[14px] leading-relaxed text-ink-2">
                    {labelA} <b className="tnum">{Math.round(result.model_team_a.team1_win_prob * 100)}%</b>, {labelB}{' '}
                    <b className="tnum">{Math.round(result.model_team_b.team1_win_prob * 100)}%</b> against {oppLabel}: a difference of{' '}
                    <b className="tnum">{signed(result.model_delta_wp * 100, 1)} pts</b>.{' '}
                    {Math.sign(result.model_delta_wp) === Math.sign(result.delta_wp) || Math.abs(result.model_delta_wp) < 0.005
                      ? 'It points the same way as the simulation.'
                      : 'It points the other way from the simulation, so treat the difference as uncertain.'}
                  </p>
                  <ul className="mt-2 space-y-0.5 text-[13px] text-ink-2" data-testid="model-compare-calls">
                    {[
                      { l: labelA, m: result.model_team_a },
                      { l: labelB, m: result.model_team_b },
                    ].map(({ l, m }) => {
                      const v = modelVerdict(m.confident_pick, m.team1_win_prob, l, oppLabel)
                      return (
                        <li key={l}>
                          Model's call for {l}: <b>{v.kind === 'none' ? 'no firm call for this format' : v.headline.replace(/^Too/, 'too')}</b>
                        </li>
                      )
                    })}
                  </ul>
                  <p className="mt-1 text-[12px] text-ink-3">
                    It names a winner only when it is confident enough that such calls were right about 80% of the time or better on unseen 2026 matches.{' '}
                    The model looks at XI strength, experience, venue and head-to-head, and was right about 67% of the time on 2026 men's T20 matches it never trained on. It has no
                    confidence interval for a single change, so small differences mean little.
                  </p>
                </div>
              )}
            </motion.div>
          ) : (
            <motion.div key="e" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} className="rounded-[4px] border border-dashed border-rule-strong">
              <EmptyState title="No comparison yet">
                Load variant A, press “Copy to B”, swap a player or two in B, then load an opponent and compare.
              </EmptyState>
            </motion.div>
          )}
        </AnimatePresence>
      </section>
    </div>
  )
}
