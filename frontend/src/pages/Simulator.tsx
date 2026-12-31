import { useEffect, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { ArrowLeftRight, Loader2, Play } from 'lucide-react'
import PageHeader from '../components/ui/PageHeader'
import Button from '../components/ui/Button'
import Segmented from '../components/ui/Segmented'
import Skeleton from '../components/ui/Skeleton'
import Notice, { EmptyState, apiErrorText } from '../components/ui/Notice'
import { CountUp, EASE } from '../components/ui/motion'
import MatchContextPanel, { PITCH_OPTIONS } from '../components/cricket/MatchContextPanel'
import TeamPanel from '../components/cricket/TeamPanel'
import { ProbabilitySplit, ScoreRangePlot, TableToggle } from '../components/charts/Charts'
import { useGender } from '../lib/genderContext'
import { api } from '../lib/api'
import type { PitchCondition, PlayerIn, SimulateResponse, TossDecision } from '../lib/api'
import { addPlayerWithProfile } from '../lib/players'
import { FORMATS, FORMAT_LABEL, mcInterval } from '../lib/format'
import { modelVerdict } from '../lib/verdict'

const FORMAT_OPTIONS = FORMATS.map((f) => ({ value: f, label: FORMAT_LABEL[f] }))
const N_SIMS = 5000

interface Run {
  id: number
  t1: string
  t2: string
  format: string
  pitch: string
  res: SimulateResponse
}

export default function Simulator() {
  const { gender } = useGender()
  const [format, setFormat] = useState<string>('t20')
  const [team1, setTeam1] = useState<PlayerIn[]>([])
  const [team2, setTeam2] = useState<PlayerIn[]>([])
  const [name1, setName1] = useState<string | null>(null)
  const [name2, setName2] = useState<string | null>(null)
  const [result, setResult] = useState<SimulateResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [runs, setRuns] = useState<Run[]>([])

  const [venue, setVenue] = useState<string | null>(null)
  const [pitchCondition, setPitchCondition] = useState<PitchCondition>('auto')
  const [tossDecision, setTossDecision] = useState<TossDecision | null>(null)

  useEffect(() => {
    setTeam1([])
    setTeam2([])
    setName1(null)
    setName2(null)
    setResult(null)
  }, [format, gender])

  // A changed side or condition makes the last result stale; without this the
  // old probabilities stayed on screen under the new team's name.
  useEffect(() => setResult(null), [team1, team2, venue, pitchCondition, tossDecision])

  const ready = team1.length === 11 && team2.length === 11
  const label1 = name1 ?? 'Team 1'
  const label2 = name2 ?? 'Team 2'

  const simulate = async () => {
    if (!ready) return
    setLoading(true)
    setError('')
    try {
      const r = await api.simulate(
        team1,
        team2,
        format,
        gender,
        { venue, pitchCondition, tossDecision, team1Name: name1, team2Name: name2 },
        N_SIMS,
      )
      setResult(r)
      setRuns((prev) =>
        [
          {
            id: Date.now(),
            t1: label1,
            t2: label2,
            format,
            pitch: PITCH_OPTIONS.find((p) => p.value === pitchCondition)?.label ?? pitchCondition,
            res: r,
          },
          ...prev,
        ].slice(0, 6),
      )
    } catch (e) {
      setError(apiErrorText(e, 'The simulation failed.'))
    }
    setLoading(false)
  }

  const swapSides = () => {
    setTeam1(team2)
    setTeam2(team1)
    setName1(name2)
    setName2(name1)
    setResult(null)
  }

  const ci1 = result ? mcInterval(result.team1_win_prob, N_SIMS) : null
  const ci2 = result ? mcInterval(result.team2_win_prob, N_SIMS) : null
  // Headline: the calibrated match-outcome model when one exists (it beat the
  // simulator on held-out matches: docs/MODEL_EVALUATION.md); otherwise the
  // simulated split. The simulated distribution is always shown below.
  const model = result?.model ?? null
  const p1 = model ? model.team1_win_prob : (result?.team1_win_prob ?? 0)
  const p2 = model ? model.team2_win_prob : (result?.team2_win_prob ?? 0)
  const favourite = result ? (p1 >= p2 ? label1 : label2) : null
  const gap = Math.abs(p1 - p2)

  return (
    <div>
      <PageHeader
        index="03"
        kicker="Match Simulator"
        title="Play it out, five thousand times."
        description="Pick two XIs and the conditions. The simulator plays the match ball by ball with the trained outcome model and reports how often each side wins and what they score."
      >
        <Segmented options={FORMAT_OPTIONS} value={format as (typeof FORMATS)[number]} onChange={setFormat} label="Format" />
      </PageHeader>

      <MatchContextPanel
        className="mb-6"
        format={format}
        gender={gender}
        showOpponent={false}
        venue={venue}
        onVenueChange={setVenue}
        pitchCondition={pitchCondition}
        onPitchChange={setPitchCondition}
        tossDecision={tossDecision}
        onTossChange={setTossDecision}
      />

      <div className="grid items-start gap-4 md:grid-cols-[1fr_auto_1fr]">
        <TeamPanel
          label="Team 1"
          teamName={name1}
          swatch="bg-team-a"
          team={team1}
          format={format}
          gender={gender}
          onError={setError}
          onAdd={(p) => team1.length < 11 && addPlayerWithProfile(p, format, gender, setTeam1)}
          onRemove={(id) => setTeam1((prev) => prev.filter((p) => p.player_id !== id))}
          onLoad={(players, n) => {
            setTeam1(players)
            setName1(n)
          }}
          onClear={() => {
            setTeam1([])
            setName1(null)
          }}
        />
        <div className="flex items-center justify-center md:flex-col md:pt-24">
          <span className="font-display text-[28px] italic text-ink-3">v</span>
          <button
            type="button"
            onClick={swapSides}
            className="ml-3 rounded-full border border-rule p-2 text-ink-3 hover:border-ink hover:text-ink md:ml-0 md:mt-3 cursor-pointer"
            aria-label="Swap the two teams"
            title="Swap sides"
          >
            <ArrowLeftRight className="h-4 w-4" />
          </button>
        </div>
        <TeamPanel
          label="Team 2"
          teamName={name2}
          swatch="bg-team-b"
          team={team2}
          format={format}
          gender={gender}
          onError={setError}
          onAdd={(p) => team2.length < 11 && addPlayerWithProfile(p, format, gender, setTeam2)}
          onRemove={(id) => setTeam2((prev) => prev.filter((p) => p.player_id !== id))}
          onLoad={(players, n) => {
            setTeam2(players)
            setName2(n)
          }}
          onClear={() => {
            setTeam2([])
            setName2(null)
          }}
        />
      </div>

      <div className="mt-6 flex flex-col items-center gap-2">
        <Button variant="accent" size="lg" onClick={simulate} disabled={!ready || loading}>
          {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
          {loading ? `Simulating ${N_SIMS.toLocaleString()} matches…` : `Simulate ${N_SIMS.toLocaleString()} matches`}
        </Button>
        {!ready && <span className="text-[12px] text-ink-3">Both sides need exactly eleven players.</span>}
      </div>

      {error && <Notice tone="error" className="mt-6">{error}</Notice>}

      <section aria-live="polite" className="mt-12">
        <AnimatePresence mode="wait">
          {loading && !result ? (
            <motion.div key="loading" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} className="space-y-4">
              <Skeleton className="h-40" />
              <Skeleton className="h-32" />
            </motion.div>
          ) : result ? (
            <motion.div key="result" initial={{ opacity: 0, y: 14 }} animate={{ opacity: loading ? 0.5 : 1, y: 0 }} transition={{ duration: 0.5, ease: EASE }}>
              {/* Match headline */}
              <div className="mb-8 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
                <div className="min-w-0">
                  <div className="eyebrow mb-2">{model ? 'Calibrated forecast' : 'Simulated match'} · {FORMAT_LABEL[format]}</div>
                  <h2 className="font-display text-[34px] leading-[1.02] sm:text-[52px] break-words">
                    {label1} <span className="italic text-ink-3 text-[0.6em]">vs</span> {label2}
                  </h2>
                </div>
                <div className="shrink-0 sm:text-right">
                  <div className="font-display text-[56px] leading-none text-oxblood tnum sm:text-[72px]">
                    <CountUp value={Math.max(p1, p2) * 100} format={(v) => v.toFixed(0)} />
                  </div>
                  <div className="eyebrow mt-1 text-oxblood">{gap < 0.04 ? 'Toss-up' : `${favourite} favoured`}</div>
                </div>
              </div>

              {model && (
                <div className="mb-10 border-t-2 border-ink pt-6" data-testid="model-forecast">
                  <div className="eyebrow mb-4">Win chance · calibrated match model</div>
                  {(() => {
                    const v = modelVerdict(model.confident_pick, model.team1_win_prob, label1, label2)
                    return (
                      <div
                        className={`mb-5 rounded-[3px] border px-4 py-3 ${v.kind === 'pick' ? 'border-pitch/40 bg-pitch-soft' : 'border-rule bg-paper-2/60'}`}
                        data-testid="model-verdict"
                        data-kind={v.kind}
                      >
                        <div className="eyebrow text-ink-3">Model's call</div>
                        <div className="mt-1 font-display text-[24px] leading-tight sm:text-[28px]">{v.headline}</div>
                        <p className="mt-1 text-[12px] leading-relaxed text-ink-3">{v.detail}</p>
                      </div>
                    )
                  })()}
                  <div className="grid grid-cols-2 gap-4">
                    {[
                      { l: label1, p: model.team1_win_prob, c: 'bg-team-a', align: '' },
                      { l: label2, p: model.team2_win_prob, c: 'bg-team-b', align: 'text-right' },
                    ].map(({ l, p, c, align }) => (
                      <div key={l} className={align}>
                        <div className={`eyebrow flex items-center gap-2 ${align ? 'justify-end' : ''}`}>
                          {!align && <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${c}`} />}
                          <span className="truncate">{l}</span>
                          {align && <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${c}`} />}
                        </div>
                        <span className="mt-2 block font-display text-[40px] leading-none tnum sm:text-[56px]" data-testid="model-prob">
                          {Math.round(p * 100)}%
                        </span>
                      </div>
                    ))}
                  </div>
                  <div className="mt-5">
                    <ProbabilitySplit a={model.team1_win_prob} b={model.team2_win_prob} tie={0} labelA={label1} labelB={label2} height="h-3" />
                  </div>
                  <p className="mt-3 text-[12px] leading-relaxed text-ink-3">
                    {model.moment === 'post_toss' ? 'Uses who bats first. ' : 'Before the toss. '}
                    Fitted only on matches before each prediction and scored on 2026 matches it never trained on, where it picked the
                    winner of men's T20s about 67% of the time. Treat it as an estimate, not a certainty.
                    {model.n_unknown_players > 0 && ` ${model.n_unknown_players} player(s) have no match history and are rated as debutants.`}
                    {model.data_through && ` Data through ${model.data_through}.`}
                  </p>
                </div>
              )}

              {/* Win probability */}
              <div className="border-t-2 border-ink pt-6">
                <div className="eyebrow mb-6">Simulated outcome distribution · {N_SIMS.toLocaleString()} simulations</div>
                <div className="grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-end gap-2 sm:gap-4">
                  <div>
                    <div className="eyebrow flex items-center gap-2">
                      <span className="h-2.5 w-2.5 shrink-0 rounded-full bg-team-a" />
                      <span className="truncate">{label1}</span>
                    </div>
                    <div className="mt-2 font-display text-[36px] leading-none tnum min-[420px]:text-[44px] sm:text-[64px] lg:text-[88px]">
                      <CountUp value={result.team1_win_prob * 100} format={(v) => `${v.toFixed(1)}%`} />
                    </div>
                    {ci1 && <div className="mt-2 text-[12px] text-ink-3 tnum">95% range {(ci1[0] * 100).toFixed(1)}–{(ci1[1] * 100).toFixed(1)}%</div>}
                  </div>
                  <div className="pb-4 text-center">
                    <div className="eyebrow text-[10px]">Tie</div>
                    <div className="stat text-[15px] text-ink-2">{(result.tie_prob * 100).toFixed(1)}%</div>
                  </div>
                  <div className="text-right">
                    <div className="eyebrow flex items-center justify-end gap-2 text-right">
                      <span className="truncate">{label2}</span>
                      <span className="h-2.5 w-2.5 rounded-full bg-team-b" />
                    </div>
                    <div className="mt-2 font-display text-[36px] leading-none tnum min-[420px]:text-[44px] sm:text-[64px] lg:text-[88px]">
                      <CountUp value={result.team2_win_prob * 100} format={(v) => `${v.toFixed(1)}%`} />
                    </div>
                    {ci2 && <div className="mt-2 text-[12px] text-ink-3 tnum">95% range {(ci2[0] * 100).toFixed(1)}–{(ci2[1] * 100).toFixed(1)}%</div>}
                  </div>
                </div>
                <div className="mt-6">
                  <ProbabilitySplit a={result.team1_win_prob} b={result.team2_win_prob} tie={result.tie_prob} labelA={label1} labelB={label2} height="h-4" />
                </div>
                <p className="mx-auto mt-5 max-w-2xl text-center font-display text-[20px] leading-snug text-ink-2 sm:text-[22px]">
                  {gap < 0.04
                    ? 'Too close to call: the two sides win about as often as each other.'
                    : `${favourite} win about ${(Math.max(p1, p2) * 100).toFixed(0)} times in a hundred.`}
                </p>
                <p className="mt-2 text-center text-[11px] text-ink-3">
                  The 95% ranges reflect simulation noise only, not uncertainty in the model itself.
                  {model && ' The simulator is used for the score ranges; its own win split is less reliable than the calibrated forecast above.'}
                </p>
                {gap >= 0.04 && Math.max(p1, p2) < 0.65 && (
                  <Notice tone="caution" title="Upset risk" className="mx-auto mt-5 max-w-2xl">
                    {favourite === label1 ? label2 : label1} still win about {(Math.min(p1, p2) * 100).toFixed(0)} of every 100. A lead this size is easily overturned on the day.
                  </Notice>
                )}
              </div>

              {/* Scores */}
              <div className="mt-12 grid gap-8 lg:grid-cols-[1.4fr_1fr]">
                <div className="min-w-0">
                  <div className="mb-4 flex items-end justify-between border-b border-ink pb-2">
                    <h3 className="font-display text-[26px] leading-none">Projected scores</h3>
                    <span className="text-[11px] text-ink-3">band 10th–90th percentile · tick median · dot mean</span>
                  </div>
                  <ScoreRangePlot
                    rows={[
                      { label: label1, color: 'var(--color-team-a)', ...result.team1_scores },
                      { label: label2, color: 'var(--color-team-b)', ...result.team2_scores },
                    ]}
                  />
                  <TableToggle>
                    <table className="w-full text-[12px] tnum">
                      <thead>
                        <tr className="border-b border-rule text-left text-ink-3">
                          <th className="py-1.5 font-medium">Team</th>
                          <th className="font-medium">Mean</th>
                          <th className="font-medium">Median</th>
                          <th className="font-medium">SD</th>
                          <th className="font-medium">10th</th>
                          <th className="font-medium">90th</th>
                        </tr>
                      </thead>
                      <tbody>
                        {[
                          [label1, result.team1_scores],
                          [label2, result.team2_scores],
                        ].map(([l, s]) => {
                          const sc = s as SimulateResponse['team1_scores']
                          return (
                            <tr key={l as string} className="border-b border-rule/60">
                              <td className="py-1.5">{l as string}</td>
                              <td>{sc.mean.toFixed(1)}</td>
                              <td>{sc.median.toFixed(0)}</td>
                              <td>{sc.std.toFixed(1)}</td>
                              <td>{sc.q10.toFixed(0)}</td>
                              <td>{sc.q90.toFixed(0)}</td>
                            </tr>
                          )
                        })}
                      </tbody>
                    </table>
                  </TableToggle>
                </div>
                <div className="grid grid-cols-2 gap-x-6 self-start">
                  {[
                    { l: label1, s: result.team1_scores, c: 'bg-team-a' },
                    { l: label2, s: result.team2_scores, c: 'bg-team-b' },
                  ].map(({ l, s, c }) => (
                    <div key={l} className="border-t border-ink pt-3">
                      <div className="eyebrow flex items-center gap-2">
                        <span className={`h-2 w-2 rounded-full ${c}`} />
                        <span className="truncate">{l}</span>
                      </div>
                      <div className="mt-2 font-display text-[44px] leading-none tnum">
                        <CountUp value={s.mean} format={(v) => v.toFixed(0)} />
                      </div>
                      <div className="mt-1 text-[12px] text-ink-3 tnum">
                        mean runs · 80% between {s.q10.toFixed(0)} and {s.q90.toFixed(0)}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </motion.div>
          ) : (
            <motion.div key="empty" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
              <div className="rounded-[4px] border border-dashed border-rule-strong">
                <EmptyState title="No simulation yet">Load two XIs above and run the simulation. Results show win chances, ties and the spread of scores.</EmptyState>
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </section>

      {runs.length > 1 && (
        <section className="mt-14">
          <div className="mb-3 flex items-end justify-between border-b border-ink pb-2">
            <h3 className="font-display text-[24px] leading-none">This session</h3>
            <span className="text-[11px] text-ink-3">Your last {runs.length} runs, newest first</span>
          </div>
          <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Runs this session">
            <table className="w-full min-w-[560px] text-[13px] tnum">
              <thead>
                <tr className="text-left text-[11px] uppercase tracking-[0.1em] text-ink-3">
                  <th className="py-2 font-medium">Match</th>
                  <th className="font-medium">Format</th>
                  <th className="font-medium">Pitch</th>
                  <th className="text-right font-medium">Team 1</th>
                  <th className="text-right font-medium">Team 2</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((r) => (
                  <tr key={r.id} className="border-t border-rule">
                    <td className="py-2">
                      {r.t1} <span className="text-ink-4">v</span> {r.t2}
                    </td>
                    <td>{FORMAT_LABEL[r.format]}</td>
                    <td className="text-ink-3">{r.pitch}</td>
                    <td className="text-right">{((r.res.model?.team1_win_prob ?? r.res.team1_win_prob) * 100).toFixed(1)}%</td>
                    <td className="text-right">{((r.res.model?.team2_win_prob ?? r.res.team2_win_prob) * 100).toFixed(1)}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  )
}
