import { useEffect, useMemo, useState } from 'react'
import { AnimatePresence, LayoutGroup, motion } from 'framer-motion'
import { ArrowLeftRight, Loader2, Plus, RotateCcw, Sparkles, Trash2, X } from 'lucide-react'
import clsx from 'clsx'
import PageHeader from '../components/ui/PageHeader'
import Card, { CardHeader } from '../components/ui/Card'
import Badge, { roleBadgeVariant } from '../components/ui/Badge'
import Button from '../components/ui/Button'
import Segmented from '../components/ui/Segmented'
import Notice, { EmptyState, apiErrorText } from '../components/ui/Notice'
import { CountUp, EASE } from '../components/ui/motion'
import GroundXI, { PlayerToken } from '../components/cricket/Ground'
import MatchContextPanel from '../components/cricket/MatchContextPanel'
import TeamLoader from '../components/cricket/TeamLoader'
import PlayerSearch from '../components/cricket/PlayerSearch'
import { IntervalPlot } from '../components/charts/Charts'
import { useGender } from '../lib/genderContext'
import { api } from '../lib/api'
import type { CompareResponse, PitchCondition, PlayerIn, RecommendResponse, TossDecision } from '../lib/api'
import {
  ROLE_GROUP_LABEL,
  addPlayerWithProfile,
  composition,
  compositionChecks,
  maxOversPerBowler,
  roleLabel,
  isUnrated,
  squadPlayerToPlayerIn,
  surname,
  type RoleGroup,
} from '../lib/players'
import { FORMATS, FORMAT_LABEL, signed } from '../lib/format'

const FORMAT_OPTIONS = FORMATS.map((f) => ({ value: f, label: FORMAT_LABEL[f] }))
type SortKey = 'squad' | 'bat' | 'bowl'

const ROLE_BAR: Record<RoleGroup, string> = {
  bat: 'bg-role-bat',
  bowl: 'bg-role-bowl',
  allround: 'bg-role-allround',
  keeper: 'bg-role-keeper',
}

export default function SquadBuilder() {
  const { gender } = useGender()
  const [format, setFormat] = useState<string>('t20')
  const [squad, setSquad] = useState<PlayerIn[]>([])
  const [squadName, setSquadName] = useState<string | null>(null)
  const [xiIds, setXiIds] = useState<string[]>([])
  const [result, setResult] = useState<RecommendResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [sort, setSort] = useState<SortKey>('squad')

  const [opponentTeam, setOpponentTeam] = useState<string | null>(null)
  const [venue, setVenue] = useState<string | null>(null)
  const [pitchCondition, setPitchCondition] = useState<PitchCondition>('auto')
  const [tossDecision, setTossDecision] = useState<TossDecision | null>(null)

  const [test, setTest] = useState<CompareResponse | null>(null)
  const [testing, setTesting] = useState(false)
  const [testError, setTestError] = useState('')

  // Format or gender changed: the squad and result belong to the old scope.
  useEffect(() => {
    setSquad([])
    setSquadName(null)
    setXiIds([])
    setResult(null)
    setOpponentTeam(null)
    setError('')
  }, [format, gender])

  // A changed context makes the last optimiser answer stale.
  useEffect(() => {
    setResult(null)
    setTest(null)
  }, [opponentTeam, venue, pitchCondition, tossDecision])

  useEffect(() => setTest(null), [xiIds])

  const byId = useMemo(() => new Map(squad.map((p) => [p.player_id, p])), [squad])
  const xi = xiIds.map((id) => byId.get(id)).filter((p): p is PlayerIn => !!p)
  const onField = new Set(xiIds)
  const bench = squad.filter((p) => !onField.has(p.player_id))
  const sortedBench =
    sort === 'squad'
      ? bench
      : [...bench].sort((a, b) =>
          isUnrated(a) !== isUnrated(b) ? (isUnrated(a) ? 1 : -1) : sort === 'bat' ? b.bat_rating - a.bat_rating : b.bowl_rating - a.bowl_rating,
        )

  const optimalIds = useMemo(() => (result ? result.xi.map((p) => p.player_id) : []), [result])
  const optimalSet = new Set(optimalIds)
  const isOptimal = !!result && xiIds.length === 11 && xiIds.every((id) => optimalSet.has(id))
  const brought = xiIds.filter((id) => !optimalSet.has(id))
  const dropped = optimalIds.filter((id) => !onField.has(id))
  const singleSwap =
    result && brought.length === 1 && dropped.length === 1 ? result.swap_matrix?.[brought[0]]?.[dropped[0]] : undefined

  const battingPosition = useMemo(() => {
    if (!isOptimal || !result) return undefined
    return new Map(result.batting_order.map((id, i) => [id, i + 1]))
  }, [isOptimal, result])

  const loadSquad = (players: PlayerIn[], name: string | null) => {
    setSquad(players)
    setSquadName(name)
    setXiIds([])
    setResult(null)
    setError('')
  }

  const addToField = (id: string) => setXiIds((prev) => (prev.includes(id) || prev.length >= 11 ? prev : [...prev, id]))
  const removeFromField = (id: string) => setXiIds((prev) => prev.filter((x) => x !== id))
  const dropFromSquad = (id: string) => {
    setSquad((prev) => prev.filter((p) => p.player_id !== id))
    setXiIds((prev) => prev.filter((x) => x !== id))
    setResult(null)
  }

  const recommend = async () => {
    if (squad.length < 11) {
      setError('The optimiser needs at least 11 players in the squad.')
      return
    }
    setError('')
    setLoading(true)
    try {
      const r = await api.recommend(squad, format, gender, opponentTeam, { venue, pitchCondition, tossDecision })
      setResult(r)
      const ids = new Set(r.xi.map((p) => p.player_id))
      const ordered = r.batting_order.filter((id) => ids.has(id))
      setXiIds(ordered.length === r.xi.length ? ordered : r.xi.map((p) => p.player_id))
    } catch (e) {
      setError(apiErrorText(e, 'The optimiser could not pick an XI.'))
    }
    setLoading(false)
  }

  const applySwap = (inId: string, outId: string) =>
    setXiIds((prev) => prev.map((id) => (id === outId ? inId : id)))

  const restoreOptimal = () => {
    if (!result) return
    const ids = new Set(optimalIds)
    const ordered = result.batting_order.filter((id) => ids.has(id))
    setXiIds(ordered.length === optimalIds.length ? ordered : optimalIds)
  }

  const runTest = async () => {
    if (!result || !opponentTeam || xi.length !== 11) return
    setTesting(true)
    setTestError('')
    try {
      const opp = await api.getSquad(opponentTeam, format, gender)
      const oppXI = opp.players.slice(0, 11).map(squadPlayerToPlayerIn)
      if (oppXI.length < 11) throw new Error(`${opponentTeam} has fewer than 11 players in the data.`)
      const optimalXI = optimalIds.map((id) => byId.get(id)).filter((p): p is PlayerIn => !!p)
      const r = await api.compare(xi, optimalXI, oppXI, format, gender, {
        venue,
        pitchCondition,
        team1Name: squadName,
        team2Name: opponentTeam,
      })
      setTest(r)
    } catch (e) {
      setTestError(apiErrorText(e, 'The comparison could not be run.'))
    }
    setTesting(false)
  }

  const comp = composition(xi)
  const checks = compositionChecks(xi, format)
  const cap = maxOversPerBowler(format)
  const swaps = useMemo(() => {
    if (!result?.swap_matrix) return []
    const out: { inId: string; outId: string; delta: number }[] = []
    for (const [inId, targets] of Object.entries(result.swap_matrix))
      for (const [outId, delta] of Object.entries(targets)) out.push({ inId, outId, delta })
    return out.sort((a, b) => b.delta - a.delta).slice(0, 8)
  }, [result])
  const name = (id: string) => byId.get(id)?.name ?? result?.xi.find((p) => p.player_id === id)?.name ?? id

  return (
    <div>
      <PageHeader
        index="02"
        kicker="XI Builder"
        title="Pick the eleven."
        description="Load a squad, let the optimiser choose the XI with the best simulated win chance, then move players on and off the field to test your own calls."
      >
        <Segmented options={FORMAT_OPTIONS} value={format as (typeof FORMATS)[number]} onChange={setFormat} label="Format" />
      </PageHeader>

      {/* Context */}
      <section aria-label="Squad and match context" className="mb-8 grid gap-4 lg:grid-cols-[320px_1fr]">
        <div className="rounded-[4px] border border-rule bg-card p-4 sm:p-5">
          <div className="eyebrow mb-1.5">Squad</div>
          <div className="mb-3 font-display text-[22px] leading-tight">{squadName ?? (squad.length ? 'Custom squad' : 'No squad loaded')}</div>
          <TeamLoader
            format={format}
            gender={gender}
            label="Load a team squad"
            onError={setError}
            onLoad={(s) => loadSquad(s.players.slice(0, 18).map(squadPlayerToPlayerIn), s.team)}
          />
          <div className="mt-2.5">
            <PlayerSearch
              placeholder="Add a player by name"
              excludeIds={squad.map((p) => p.player_id)}
              onPick={(p) => {
                addPlayerWithProfile(p, format, gender, setSquad)
                setResult(null)
              }}
            />
          </div>
        </div>
        <MatchContextPanel
          format={format}
          gender={gender}
          excludeTeam={squadName ?? undefined}
          opponentTeam={opponentTeam}
          onOpponentChange={setOpponentTeam}
          venue={venue}
          onVenueChange={setVenue}
          pitchCondition={pitchCondition}
          onPitchChange={setPitchCondition}
          tossDecision={tossDecision}
          onTossChange={setTossDecision}
        />
      </section>

      {error && <Notice tone="error" className="mb-6">{error}</Notice>}

      <LayoutGroup>
        <div className="grid gap-6 lg:grid-cols-[320px_1fr] xl:grid-cols-[320px_1fr_360px]">
          {/* Bench */}
          <section aria-label="Squad" className="order-2 min-w-0 lg:order-1">
            <div className="mb-3 flex items-end justify-between border-b border-ink pb-2">
              <div>
                <div className="eyebrow">Squad · {bench.length} available</div>
              </div>
              {squad.length > 0 && (
                <button type="button" className="text-[12px] text-ink-3 hover:text-oxblood cursor-pointer" onClick={() => loadSquad([], null)}>
                  Clear squad
                </button>
              )}
            </div>
            {squad.length > 0 && (
              <div className="mb-3 flex items-center justify-between gap-2">
                <span className="text-[12px] text-ink-3">Sort</span>
                <Segmented
                  size="sm"
                  options={[
                    { value: 'squad', label: 'Squad' },
                    { value: 'bat', label: 'Bat' },
                    { value: 'bowl', label: 'Bowl' },
                  ]}
                  value={sort}
                  onChange={setSort}
                  label="Sort squad"
                />
              </div>
            )}
            {squad.length === 0 ? (
              <div className="rounded-[4px] border border-dashed border-rule-strong">
                <EmptyState title="Start with a squad">Load a team above, or add players by name. Eleven or more lets the optimiser choose.</EmptyState>
              </div>
            ) : (
              <ul className="max-h-[640px] space-y-px overflow-y-auto pr-1">
                <AnimatePresence initial={false}>
                  {sortedBench.map((p) => (
                    <motion.li
                      key={p.player_id}
                      layout
                      initial={{ opacity: 0 }}
                      animate={{ opacity: 1 }}
                      exit={{ opacity: 0, transition: { duration: 0.12 } }}
                      transition={{ duration: 0.3, ease: EASE }}
                      className="group flex items-center gap-3 rounded-[3px] px-2 py-2 hover:bg-card"
                    >
                      <button
                        type="button"
                        onClick={() => addToField(p.player_id)}
                        disabled={xiIds.length >= 11}
                        className="flex min-w-0 flex-1 items-center gap-3 text-left cursor-pointer disabled:cursor-not-allowed"
                        title={xiIds.length >= 11 ? 'The XI is full: take someone off first' : 'Put on the field'}
                      >
                        <PlayerToken player={p} size={34} />
                        <span className="min-w-0 flex-1">
                          <span className="block truncate text-[13px] font-medium text-ink">{p.name}</span>
                          <span className="mt-0.5 flex items-center gap-1.5">
                            <Badge variant={roleBadgeVariant(p.is_keeper ? 'keeper' : p.role)}>{p.is_keeper ? 'WK' : roleLabel(p.role)}</Badge>
                          </span>
                        </span>
                        {isUnrated(p) ? (
                          <span className="shrink-0 text-[11px] text-ink-3" title="No rating snapshot in this format">Unrated</span>
                        ) : (
                          <span className="stat shrink-0 text-right text-[11px] leading-tight text-ink-3">
                            <span className="block" title="Batting rating">{p.bat_rating.toFixed(1)}</span>
                            <span className="block" title="Bowling rating, higher is better">{p.bowl_rating.toFixed(1)}</span>
                          </span>
                        )}
                        <Plus aria-hidden className="h-4 w-4 shrink-0 text-ink-4 group-hover:text-oxblood" />
                        <span className="sr-only">, put {p.name} on the field</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => dropFromSquad(p.player_id)}
                        className="rounded p-1 text-ink-4 opacity-100 hover:text-oxblood sm:opacity-0 sm:group-hover:opacity-100 focus:opacity-100 cursor-pointer"
                        aria-label={`Remove ${p.name} from the squad`}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </motion.li>
                  ))}
                </AnimatePresence>
              </ul>
            )}
            {squad.length > 0 && (
              <p className="mt-3 text-[11px] leading-relaxed text-ink-3">
                Right-hand figures are the batting rating and the bowling rating (higher is better for both) from the ability model.
              </p>
            )}
          </section>

          {/* Ground */}
          <section aria-label="The XI on the ground" className="order-1 min-w-0 lg:order-2">
            <div className="mb-4 flex flex-wrap items-end justify-between gap-4 border-b border-ink pb-3">
              <div>
                <div className="eyebrow mb-1">
                  {!result ? 'Your XI' : isOptimal ? 'Optimal XI' : `Your XI · ${brought.length} change${brought.length === 1 ? '' : 's'} from optimal`}
                </div>
                <div className="flex items-baseline gap-3">
                  <span className="font-display text-[52px] leading-none tnum">
                    {result ? (
                      result.win_prob_kind === 'rating_score' ? (
                        <CountUp value={result.win_prob * 100} format={(v) => v.toFixed(0)} />
                      ) : (
                        <CountUp value={result.win_prob * 100} format={(v) => `${v.toFixed(1)}%`} />
                      )
                    ) : (
                      <span className="text-ink-4">—</span>
                    )}
                  </span>
                  <span className="text-[13px] text-ink-3">
                    {!result
                      ? 'win chance appears after optimising'
                      : result.win_prob_kind === 'rating_score'
                        ? 'rating score out of 100, not a win chance: choose an opponent to simulate one'
                        : 'simulated win chance of the optimal XI'}
                  </span>
                </div>
                {singleSwap != null && (
                  <div className={clsx('mt-1 text-[13px] tnum', singleSwap >= 0 ? 'text-pitch' : 'text-oxblood')}>
                    This swap: {signed(singleSwap * 100, 1, ' pts')} by the optimiser's swap test
                  </div>
                )}
              </div>
              <div className="flex flex-wrap gap-2">
                {result && !isOptimal && (
                  <Button variant="secondary" size="sm" onClick={restoreOptimal}>
                    <RotateCcw className="h-3.5 w-3.5" /> Back to optimal
                  </Button>
                )}
                {xiIds.length > 0 && (
                  <Button variant="ghost" size="sm" onClick={() => setXiIds([])}>
                    <X className="h-3.5 w-3.5" /> Clear field
                  </Button>
                )}
                <Button variant="accent" onClick={recommend} disabled={squad.length < 11 || loading}>
                  {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />}
                  {loading ? 'Simulating…' : 'Pick the optimal XI'}
                </Button>
              </div>
            </div>
            <div className="relative">
              <GroundXI players={xi} battingPosition={battingPosition} onRemove={removeFromField} />
              <AnimatePresence>
                {loading && (
                  <motion.div
                    initial={{ opacity: 0 }}
                    animate={{ opacity: 1 }}
                    exit={{ opacity: 0 }}
                    className="absolute inset-0 flex items-center justify-center"
                  >
                    <div className="rounded-[3px] border border-rule bg-card/95 px-4 py-3 text-[13px] text-ink-2 shadow-sm">
                      Simulating candidate XIs… this can take a little while.
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>
            </div>
            <p className="mt-3 text-center text-[12px] text-ink-3">
              Tap a player in the squad to put them on the field; tap a player on the field to send them back.
            </p>
          </section>

          {/* Analysis */}
          <aside aria-label="Selection analysis" className="order-3 min-w-0 space-y-5 lg:col-span-2 xl:col-span-1">
            {/* Warnings */}
            {(result?.warnings.length || checks.length) ? (
              <div className="space-y-2">
                {result?.warnings.map((w, i) => (
                  <Notice key={`w${i}`} tone="caution" title="Optimiser warning">
                    {w}
                  </Notice>
                ))}
                {checks.length > 0 && (
                  <Notice tone="info" title="Composition check">
                    <ul className="list-disc pl-4">
                      {checks.map((c) => (
                        <li key={c}>{c}</li>
                      ))}
                    </ul>
                  </Notice>
                )}
              </div>
            ) : null}

            {/* Role distribution */}
            <Card padding="sm">
              <div className="eyebrow mb-3">Role distribution</div>
              {xi.length === 0 ? (
                <p className="text-[13px] text-ink-3">Nobody on the field yet.</p>
              ) : (
                <>
                  <div className="flex h-2.5 w-full gap-[2px]">
                    {(Object.keys(ROLE_GROUP_LABEL) as RoleGroup[]).map((g) =>
                      comp[g] ? (
                        <motion.div
                          key={g}
                          layout
                          className={clsx('h-full first:rounded-l-[2px] last:rounded-r-[2px]', ROLE_BAR[g])}
                          style={{ flexGrow: comp[g] }}
                          transition={{ duration: 0.4, ease: EASE }}
                        />
                      ) : null,
                    )}
                    {xi.length < 11 && <div className="h-full rounded-r-[2px] bg-paper-3" style={{ flexGrow: 11 - xi.length }} />}
                  </div>
                  <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1.5">
                    {(Object.keys(ROLE_GROUP_LABEL) as RoleGroup[]).map((g) => (
                      <div key={g} className="flex items-center justify-between text-[12px]">
                        <dt className="flex items-center gap-2 text-ink-2">
                          <span className={clsx('h-2 w-2 rounded-full', ROLE_BAR[g])} />
                          {ROLE_GROUP_LABEL[g]}
                        </dt>
                        <dd className="stat text-ink">{comp[g]}</dd>
                      </div>
                    ))}
                    <div className="col-span-2 mt-1 flex items-center justify-between border-t border-rule pt-1.5 text-[12px]">
                      <dt className="text-ink-2">Bowling options</dt>
                      <dd className="stat text-ink">{comp.bowlingOptions}</dd>
                    </div>
                  </dl>
                </>
              )}
            </Card>

            {/* Batting order */}
            <Card padding="sm">
              <div className="eyebrow mb-3">Batting order</div>
              {!result ? (
                <p className="text-[13px] text-ink-3">The optimiser sets the order when it picks the XI.</p>
              ) : !isOptimal ? (
                <p className="text-[13px] text-ink-3">The order is worked out for the optimal XI only. Go back to optimal to see it.</p>
              ) : (
                <ol className="space-y-0.5">
                  {result.batting_order.map((id, i) => {
                    const p = result.xi.find((x) => x.player_id === id)
                    return (
                      <motion.li
                        key={id}
                        initial={{ opacity: 0, x: -6 }}
                        animate={{ opacity: 1, x: 0 }}
                        transition={{ delay: i * 0.03, duration: 0.3 }}
                        className="flex items-center gap-3 py-1"
                      >
                        <span className="stat w-5 text-right text-[11px] text-ink-3">{i + 1}</span>
                        <span className="flex-1 truncate text-[13px] text-ink">{p?.name ?? id}</span>
                        {p && <Badge variant={roleBadgeVariant(p.is_keeper ? 'keeper' : p.role)}>{p.is_keeper ? 'WK' : roleLabel(p.role)}</Badge>}
                      </motion.li>
                    )
                  })}
                </ol>
              )}
            </Card>

            {/* Bowling allocation */}
            <Card padding="sm">
              <div className="eyebrow mb-3">Bowling allocation</div>
              {!result || !isOptimal || Object.keys(result.bowling_plan).length === 0 ? (
                <p className="text-[13px] text-ink-3">
                  {!result
                    ? 'Overs per bowler appear with the optimal XI.'
                    : !isOptimal
                      ? 'The plan belongs to the optimal XI. Go back to optimal to see it.'
                      : 'The optimiser returned no bowling plan for this format.'}
                </p>
              ) : (
                (() => {
                  const entries = Object.entries(result.bowling_plan).sort((a, b) => b[1] - a[1])
                  const max = cap ?? Math.max(...entries.map((e) => e[1]), 1)
                  const total = entries.reduce((s, e) => s + e[1], 0)
                  return (
                    <>
                      <ul className="space-y-2">
                        {entries.map(([id, overs], i) => (
                          <li key={id} className="grid grid-cols-[minmax(0,1fr)_88px_44px] items-center gap-3">
                            <span className="truncate text-[13px] text-ink">{name(id)}</span>
                            <div className="h-[6px] rounded-full bg-paper-3">
                              <motion.div
                                className="h-full rounded-full bg-role-bowl"
                                initial={{ width: 0 }}
                                animate={{ width: `${(overs / max) * 100}%` }}
                                transition={{ duration: 0.6, ease: EASE, delay: i * 0.04 }}
                              />
                            </div>
                            <span className="stat text-right text-[12px] text-ink-2">{overs} ov</span>
                          </li>
                        ))}
                      </ul>
                      <div className="mt-3 border-t border-rule pt-2 text-[12px] text-ink-3 tnum">
                        {total} overs across {entries.length} bowlers{cap ? ` · cap ${cap} each` : ''}
                      </div>
                    </>
                  )
                })()
              )}
            </Card>

            {/* Swap impact */}
            {result && swaps.length > 0 && (
              <Card padding="sm">
                <div className="eyebrow mb-1 flex items-center gap-2">
                  <ArrowLeftRight className="h-3.5 w-3.5" /> Swap impact
                </div>
                <p className="mb-3 text-[12px] text-ink-3">Best single bench-for-XI swaps, by change in simulated win chance. Tap one to try it on the field.</p>
                <ul className="space-y-0.5">
                  {swaps.map((s) => {
                    const possible = onField.has(s.outId) && !onField.has(s.inId)
                    return (
                      <li key={`${s.inId}-${s.outId}`}>
                        <button
                          type="button"
                          disabled={!possible}
                          onClick={() => applySwap(s.inId, s.outId)}
                          className="grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-3 rounded-[3px] px-2 py-1.5 text-left hover:bg-paper-2 disabled:opacity-45 cursor-pointer disabled:cursor-default"
                        >
                          <span className="truncate text-[12px] text-ink-2">
                            <span className="font-medium text-ink">{surname(name(s.inId))}</span> for {surname(name(s.outId))}
                          </span>
                          <span className={clsx('stat text-[12px]', s.delta >= 0 ? 'text-pitch' : 'text-oxblood')}>{signed(s.delta * 100, 1, ' pts')}</span>
                        </button>
                      </li>
                    )
                  })}
                </ul>
              </Card>
            )}

            {/* Alternatives */}
            {result && result.tie_set?.length > 0 && (
              <Card padding="sm">
                <div className="eyebrow mb-1">Near-optimal XIs</div>
                <p className="mb-3 text-[12px] text-ink-3">XIs the simulator could not separate from the optimal one with confidence.</p>
                <ul className="space-y-1.5">
                  {result.tie_set.slice(0, 5).map((alt, i) => {
                    const ins = alt.filter((id) => !optimalSet.has(id))
                    const outs = optimalIds.filter((id) => !alt.includes(id))
                    return (
                      <li key={i}>
                        <button
                          type="button"
                          onClick={() => setXiIds(alt.filter((id) => byId.has(id)))}
                          className="w-full rounded-[3px] border border-rule px-3 py-2 text-left text-[12px] hover:border-ink-3 cursor-pointer"
                        >
                          <span className="eyebrow mr-2 text-[10px]">Alt {i + 1}</span>
                          {ins.length === 0 ? (
                            <span className="text-ink-3">Same players as the optimal XI</span>
                          ) : (
                            <span className="text-ink-2">
                              <span className="text-pitch">+{ins.map((id) => surname(name(id))).join(', ')}</span>
                              {outs.length > 0 && <span className="text-oxblood"> −{outs.map((id) => surname(name(id))).join(', ')}</span>}
                            </span>
                          )}
                        </button>
                      </li>
                    )
                  })}
                </ul>
              </Card>
            )}

            {/* Test against optimal */}
            {result && !isOptimal && xi.length === 11 && (
              <Card padding="sm">
                <CardHeader kicker="Your call" title="Test your XI against the optimal" className="mb-3" />
                {!opponentTeam ? (
                  <p className="text-[13px] text-ink-3">Choose an opponent above to run a paired simulation of both XIs against their likely side.</p>
                ) : (
                  <>
                    <Button variant="secondary" size="sm" onClick={runTest} disabled={testing}>
                      {testing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
                      {testing ? 'Simulating 10,000 matches…' : `Run against ${opponentTeam}`}
                    </Button>
                    {testError && <Notice tone="error" className="mt-3">{testError}</Notice>}
                    {test && (
                      <div className="mt-4">
                        <div className="flex items-baseline justify-between text-[13px] tnum">
                          <span>
                            Yours <b>{(test.team_a_wp * 100).toFixed(1)}%</b>
                          </span>
                          <span>
                            Optimal <b>{(test.team_b_wp * 100).toFixed(1)}%</b>
                          </span>
                        </div>
                        <IntervalPlot estimate={test.delta_wp} lower={test.ci_lower} upper={test.ci_upper} leftLabel="optimal better" rightLabel="yours better" />
                        <p className="text-[12px] text-ink-3">
                          {test.ci_lower <= 0 && test.ci_upper >= 0
                            ? 'The 95% interval includes zero, so the simulation cannot tell the two XIs apart.'
                            : test.delta_wp > 0
                              ? 'Your XI comes out ahead, and the 95% interval stays above zero.'
                              : 'The optimal XI comes out ahead, and the 95% interval stays below zero.'}{' '}
                          Opponent: the top 11 of {opponentTeam}'s current squad.
                        </p>
                      </div>
                    )}
                  </>
                )}
              </Card>
            )}

          </aside>
        </div>
      </LayoutGroup>
    </div>
  )
}
