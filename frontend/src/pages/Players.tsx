import { useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { AnimatePresence, motion } from 'framer-motion'
import { ArrowDown, ArrowUp, X } from 'lucide-react'
import clsx from 'clsx'
import PageHeader from '../components/ui/PageHeader'
import Segmented from '../components/ui/Segmented'
import Skeleton from '../components/ui/Skeleton'
import Avatar from '../components/ui/Avatar'
import Badge, { roleBadgeVariant } from '../components/ui/Badge'
import Input from '../components/ui/Input'
import Select from '../components/ui/Select'
import Toggle from '../components/ui/Toggle'
import Notice, { EmptyState, apiErrorText } from '../components/ui/Notice'
import { CountUp, EASE } from '../components/ui/motion'
import { useGender } from '../lib/genderContext'
import { api } from '../lib/api'
import type { PlayerProfile, PlayerSearchResult, SquadPlayer } from '../lib/api'
import { batHandLabel, bowlTypeLabel, isSpin, isUnrated, roleGroup, roleLabel, type RoleGroup } from '../lib/players'
import { FORMATS, FORMAT_LABEL } from '../lib/format'

const FORMAT_OPTIONS = FORMATS.map((f) => ({ value: f, label: FORMAT_LABEL[f] }))
type Mode = 'search' | 'browse'
type SortKey = 'name' | 'bat' | 'bowl' | 'matches'
type RoleFilter = 'all' | RoleGroup
type BowlFilter = 'all' | 'pace' | 'spin' | 'none'

const PHASE_LABEL: Record<string, string> = { powerplay: 'Powerplay', middle: 'Middle overs', death: 'Death overs' }

export default function Players() {
  const { gender } = useGender()
  const [params, setParams] = useSearchParams()
  const [format, setFormat] = useState<string>('t20')
  const [mode, setMode] = useState<Mode>(params.get('team') ? 'browse' : 'search')
  const [selectedId, setSelectedId] = useState<string | null>(null)

  // Search
  const [query, setQuery] = useState('')
  const [debounced, setDebounced] = useState('')
  const [keeperOnly, setKeeperOnly] = useState(false)
  const [hand, setHand] = useState<'all' | 'R' | 'L'>('all')
  const [bowlF, setBowlF] = useState<BowlFilter>('all')

  // Browse
  const [team, setTeam] = useState<string>(params.get('team') ?? '')
  const [allTime, setAllTime] = useState(false)
  const [roleF, setRoleF] = useState<RoleFilter>('all')
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 }>({ key: 'bat', dir: -1 })
  const [nameFilter, setNameFilter] = useState('')

  // Single-column layouts put the profile under the list: bring it into view.
  useEffect(() => {
    if (!selectedId || window.innerWidth >= 1024) return
    const t = setTimeout(() => document.getElementById('player-profile')?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 120)
    return () => clearTimeout(t)
  }, [selectedId])

  useEffect(() => {
    const t = setTimeout(() => setDebounced(query.trim()), 250)
    return () => clearTimeout(t)
  }, [query])

  const search = useQuery({
    queryKey: ['search', debounced],
    queryFn: () => api.searchPlayers(debounced, 50),
    enabled: mode === 'search' && debounced.length >= 2,
  })
  const teams = useQuery({ queryKey: ['teams', format, gender, 200], queryFn: () => api.listTeams(format, gender, 200), enabled: mode === 'browse' })
  const squad = useQuery({
    queryKey: ['squad', team, format, gender, allTime],
    queryFn: () => api.getSquad(team, format, gender, allTime),
    enabled: mode === 'browse' && !!team,
  })
  const profile = useQuery({
    queryKey: ['player', selectedId, format, gender],
    queryFn: () => api.getPlayer(selectedId!, format, gender),
    enabled: !!selectedId,
  })

  const searchResults = useMemo(() => {
    let r: PlayerSearchResult[] = search.data ?? []
    if (keeperOnly) r = r.filter((p) => p.is_keeper)
    if (hand !== 'all') r = r.filter((p) => p.bat_hand === hand)
    if (bowlF === 'pace') r = r.filter((p) => p.bowl_type === 'pace')
    if (bowlF === 'spin') r = r.filter((p) => isSpin(p.bowl_type))
    if (bowlF === 'none') r = r.filter((p) => p.bowl_type === 'none')
    return [...r].sort((a, b) => a.name.localeCompare(b.name))
  }, [search.data, keeperOnly, hand, bowlF])

  const squadRows = useMemo(() => {
    let r: SquadPlayer[] = squad.data?.players ?? []
    if (roleF !== 'all') r = r.filter((p) => (p.is_keeper ? 'keeper' : roleGroup(p.role)) === roleF)
    if (nameFilter) r = r.filter((p) => p.name.toLowerCase().includes(nameFilter.toLowerCase()))
    const k = sort.key
    return [...r].sort((a, b) => {
      if ((k === 'bat' || k === 'bowl') && isUnrated(a) !== isUnrated(b)) return isUnrated(a) ? 1 : -1
      const v =
        k === 'name' ? a.name.localeCompare(b.name) : k === 'bat' ? a.bat_rating - b.bat_rating : k === 'bowl' ? a.bowl_rating - b.bowl_rating : a.recent_matches - b.recent_matches
      return v * sort.dir
    })
  }, [squad.data, roleF, nameFilter, sort])

  const rated = (squad.data?.players ?? []).filter((p) => !isUnrated(p))
  const batMax = Math.max(...rated.map((p) => p.bat_rating), 1)
  const bowlVals = rated.map((p) => p.bowl_rating)
  const bowlMin = Math.min(...bowlVals, -1)
  const bowlMax = Math.max(...bowlVals, 0)

  const pickTeam = (t: string) => {
    setTeam(t)
    setParams(t ? { team: t } : {}, { replace: true })
  }

  const toggleSort = (key: SortKey) =>
    setSort((s) => (s.key === key ? { key, dir: s.dir === 1 ? -1 : 1 } : { key, dir: key === 'name' ? 1 : -1 }))

  const SortHead = ({ k, children, className }: { k: SortKey; children: React.ReactNode; className?: string }) => (
    <th className={clsx('py-2 font-medium', className)} aria-sort={sort.key === k ? (sort.dir === 1 ? 'ascending' : 'descending') : 'none'}>
      <button type="button" onClick={() => toggleSort(k)} className="inline-flex items-center gap-1 uppercase tracking-[0.1em] hover:text-ink cursor-pointer">
        {children}
        {sort.key === k && (sort.dir === 1 ? <ArrowUp className="h-3 w-3" /> : <ArrowDown className="h-3 w-3" />)}
      </button>
    </th>
  )

  return (
    <div>
      <PageHeader
        index="04"
        kicker="Players"
        title="Every player, ball by ball."
        description="Search the player register by name, or open a squad and sort it by rating. Select anyone to see their numbers and how they play in each phase of the innings."
      >
        <Segmented options={FORMAT_OPTIONS} value={format as (typeof FORMATS)[number]} onChange={setFormat} label="Format" />
      </PageHeader>

      <div className="grid gap-8 lg:grid-cols-[minmax(0,1.05fr)_minmax(0,1fr)]">
        {/* Database */}
        <section aria-label="Player database" className="min-w-0">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3 border-b border-ink pb-3">
            <Segmented
              options={[
                { value: 'search', label: 'Search by name' },
                { value: 'browse', label: 'Browse a squad' },
              ]}
              value={mode}
              onChange={setMode}
              label="How to find players"
            />
          </div>

          {mode === 'search' ? (
            <>
              <Input icon placeholder="Type at least two letters, e.g. Kohli" value={query} onChange={(e) => setQuery(e.target.value)} onClear={() => setQuery('')} autoFocus aria-label="Search players" />
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <Segmented size="sm" label="Batting hand" options={[{ value: 'all', label: 'Any hand' }, { value: 'R', label: 'Right' }, { value: 'L', label: 'Left' }]} value={hand} onChange={setHand} />
                <Segmented
                  size="sm"
                  label="Bowling"
                  options={[
                    { value: 'all', label: 'Any bowling' },
                    { value: 'pace', label: 'Pace' },
                    { value: 'spin', label: 'Spin' },
                    { value: 'none', label: 'Non-bowler' },
                  ]}
                  value={bowlF}
                  onChange={setBowlF}
                />
                <Toggle className="ml-1" checked={keeperOnly} onChange={setKeeperOnly} label="Keepers only" />
              </div>
              <div className="mt-4">
                {debounced.length < 2 ? (
                  <EmptyState title="Find a player">Search covers every player in the register. Hand and bowling style come from the register, where they were recorded.</EmptyState>
                ) : search.isLoading ? (
                  <div className="space-y-2">
                    {Array.from({ length: 6 }).map((_, i) => (
                      <Skeleton key={i} className="h-12" />
                    ))}
                  </div>
                ) : search.isError ? (
                  <Notice tone="error">{apiErrorText(search.error, 'Search failed.')}</Notice>
                ) : searchResults.length === 0 ? (
                  <EmptyState title="No players found">Try a shorter name or loosen the filters.</EmptyState>
                ) : (
                  <>
                    <div className="mb-2 text-[12px] text-ink-3 tnum">
                      {searchResults.length} player{searchResults.length === 1 ? '' : 's'}
                    </div>
                    <ul className="divide-y divide-rule border-y border-rule">
                      {searchResults.map((p, i) => (
                        <motion.li key={p.player_id} initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: Math.min(i, 12) * 0.02 }}>
                          <button
                            type="button"
                            onClick={() => setSelectedId(p.player_id)}
                            className={clsx('flex w-full items-center gap-3 px-2 py-2.5 text-left hover:bg-card cursor-pointer', selectedId === p.player_id && 'bg-card')}
                            aria-pressed={selectedId === p.player_id}
                          >
                            <Avatar name={p.name} size={32} />
                            <span className="min-w-0 flex-1">
                              <span className="block truncate text-[14px] text-ink">{p.name}</span>
                              <span className="block truncate text-[12px] text-ink-3">
                                {[batHandLabel(p.bat_hand), bowlTypeLabel(p.bowl_type)].filter(Boolean).join(' · ') || 'Style not recorded'}
                              </span>
                            </span>
                            {p.is_keeper && <Badge variant="keeper">WK</Badge>}
                          </button>
                        </motion.li>
                      ))}
                    </ul>
                  </>
                )}
              </div>
            </>
          ) : (
            <>
              <div className="grid gap-3 sm:grid-cols-[1fr_auto]">
                <Select
                  label="Team"
                  searchable
                  placeholder={teams.isLoading ? 'Loading teams…' : 'Choose a team'}
                  value={team || null}
                  onChange={pickTeam}
                  options={[
                    ...(team && !(teams.data ?? []).some((t) => t.team === team) ? [{ value: team, label: team }] : []),
                    ...(teams.data ?? []).map((t) => ({ value: t.team, label: t.team, meta: `${t.recent_matches}m` })),
                  ]}
                />
                <Segmented size="sm" label="Squad scope" options={[{ value: 'current', label: 'Current' }, { value: 'all', label: 'All-time' }]} value={allTime ? 'all' : 'current'} onChange={(v) => setAllTime(v === 'all')} />
              </div>
              {teams.isError && (
                <Notice tone="error" className="mt-3">
                  {apiErrorText(teams.error, 'Could not load the team list.')}
                </Notice>
              )}
              {team && (
                <div className="mt-3 flex flex-wrap items-center gap-2">
                  <Segmented
                    size="sm"
                    label="Role"
                    options={[
                      { value: 'all', label: 'All' },
                      { value: 'bat', label: 'Batters' },
                      { value: 'bowl', label: 'Bowlers' },
                      { value: 'allround', label: 'All-rounders' },
                      { value: 'keeper', label: 'Keepers' },
                    ]}
                    value={roleF}
                    onChange={setRoleF}
                  />
                  <Input wrapperClassName="w-full max-w-[220px]" className="py-1.5!" icon placeholder="Filter by name" value={nameFilter} onChange={(e) => setNameFilter(e.target.value)} onClear={() => setNameFilter('')} aria-label="Filter squad by name" />
                </div>
              )}
              <div className="mt-4">
                {!team ? (
                  <EmptyState title="Choose a team">Squads come from recent line-ups in the data. Ratings are the latest from the ability model.</EmptyState>
                ) : squad.isLoading ? (
                  <Skeleton className="h-80" />
                ) : squad.isError ? (
                  <Notice tone="error">{apiErrorText(squad.error, `Could not load ${team}.`)}</Notice>
                ) : squadRows.length === 0 ? (
                  <EmptyState title="Nobody matches">Loosen the filters to see more of the squad.</EmptyState>
                ) : (
                  <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Squad table">
                    <table className="w-full min-w-[520px] text-[13px]">
                      <thead>
                        <tr className="border-b border-ink text-left text-[11px] text-ink-3">
                          <SortHead k="name">Player</SortHead>
                          <th className="py-2 font-medium uppercase tracking-[0.1em]">Role</th>
                          <SortHead k="bat" className="w-[22%]">Bat</SortHead>
                          <SortHead k="bowl" className="w-[22%]">Bowl</SortHead>
                          <SortHead k="matches" className="text-right">M</SortHead>
                        </tr>
                      </thead>
                      <tbody>
                        {squadRows.map((p) => (
                          <tr
                            key={p.player_id}
                            onClick={() => setSelectedId(p.player_id)}
                            className={clsx('cursor-pointer border-b border-rule hover:bg-card', selectedId === p.player_id && 'bg-card')}
                          >
                            <td className="py-2 pr-2">
                              <button type="button" className="flex items-center gap-2.5 text-left cursor-pointer" onClick={() => setSelectedId(p.player_id)}>
                                <Avatar name={p.name} role={p.is_keeper ? 'keeper' : p.role} size={28} />
                                <span className="truncate text-ink">{p.name}</span>
                              </button>
                            </td>
                            <td className="pr-2">
                              <Badge variant={roleBadgeVariant(p.is_keeper ? 'keeper' : p.role)}>{p.is_keeper ? 'WK' : roleLabel(p.role)}</Badge>
                            </td>
                            {isUnrated(p) ? (
                              <td colSpan={2} className="pr-3 text-[12px] text-ink-3" title="No rating snapshot in this format">
                                Unrated<span className="hidden sm:inline">: no rating snapshot in this format</span>
                              </td>
                            ) : (
                            <>
                            <td className="pr-3">
                              <div className="flex items-center gap-2">
                                <span className="stat w-10 text-[12px]">{p.bat_rating.toFixed(1)}</span>
                                <span className="h-[5px] flex-1 rounded-full bg-paper-3">
                                  <span className="block h-full rounded-full bg-role-bat" style={{ width: `${Math.max(0, (p.bat_rating / batMax) * 100)}%` }} />
                                </span>
                              </div>
                            </td>
                            <td className="pr-3">
                              <div className="flex items-center gap-2">
                                <span className="stat w-10 text-[12px]">{p.bowl_rating.toFixed(1)}</span>
                                <span className="h-[5px] flex-1 rounded-full bg-paper-3">
                                  <span className="block h-full rounded-full bg-role-bowl" style={{ width: `${((p.bowl_rating - bowlMin) / (bowlMax - bowlMin || 1)) * 100}%` }} />
                                </span>
                              </div>
                            </td>
                            </>
                            )}
                            <td className="stat text-right text-[12px] text-ink-2">{p.recent_matches}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    <p className="mt-2 text-[11px] text-ink-3">
                      Bars are scaled within this squad. Bowling ratings run negative; closer to zero is better. M = matches in the window.
                    </p>
                  </div>
                )}
              </div>
            </>
          )}
        </section>

        {/* Profile */}
        <section id="player-profile" aria-label="Player profile" aria-live="polite" className="min-w-0 scroll-mt-20 lg:sticky lg:top-24 lg:self-start">
          <AnimatePresence mode="wait">
            {!selectedId ? (
              <motion.div key="none" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} className="rounded-[4px] border border-dashed border-rule-strong">
                <EmptyState title="No player selected">Pick someone from the list to open their profile.</EmptyState>
              </motion.div>
            ) : profile.isLoading ? (
              <motion.div key="loading" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} className="space-y-3">
                <Skeleton className="h-28" />
                <Skeleton className="h-40" />
                <Skeleton className="h-48" />
              </motion.div>
            ) : profile.isError || !profile.data ? (
              <motion.div key="err" initial={{ opacity: 0 }} animate={{ opacity: 1 }}>
                <Notice tone="info" title="No profile for this format">
                  {/404/.test(String(profile.error)) ? `This player has no ${FORMAT_LABEL[format]} rating in the data.` : apiErrorText(profile.error, 'The profile could not be loaded.')}
                </Notice>
              </motion.div>
            ) : (
              <Profile key={`${profile.data.player_id}-${format}`} p={profile.data} format={format} onClose={() => setSelectedId(null)} />
            )}
          </AnimatePresence>
        </section>
      </div>
    </div>
  )
}

function Profile({ p, format, onClose }: { p: PlayerProfile; format: string; onClose: () => void }) {
  const phases = p.phase_ratings ?? []
  const srMax = Math.max(...phases.map((r) => r.bat_sr ?? 0), 1)
  const econMax = Math.max(...phases.map((r) => r.bowl_econ ?? 0), 1)
  const parts = p.name.trim().split(/\s+/)
  const last = parts.pop() ?? p.name
  const first = parts.join(' ')
  const facts: { k: string; v: string }[] = [
    { k: 'Playing role', v: roleLabel(p.role) },
    { k: 'Format', v: FORMAT_LABEL[format] },
    { k: 'Batting', v: batHandLabel(p.bat_hand) ?? 'Not recorded' },
    { k: 'Bowling', v: bowlTypeLabel(p.bowl_type) ?? 'Not recorded' },
    { k: 'Keeper', v: p.is_keeper ? 'Yes' : 'No' },
    { k: 'Balls faced', v: p.total_balls_bat.toLocaleString() },
  ]
  const stats: { k: string; v: number | null; d: number; note?: string; tone?: string }[] = [
    { k: 'Batting rating', v: p.bat_rating, d: 1, tone: 'text-role-bat' },
    { k: 'Bowling rating', v: p.bowl_rating, d: 1, note: 'closer to 0 is better', tone: 'text-role-bowl' },
    { k: 'Balls bowled', v: p.total_balls_bowl, d: 0 },
    { k: 'Strike rate', v: p.bat_sr, d: 1 },
    { k: 'Average', v: p.bat_avg, d: 1 },
    { k: 'Economy', v: p.bowl_econ, d: 2 },
    { k: 'Bowling SR', v: p.bowl_sr, d: 1 },
  ]
  return (
    <motion.article
      initial={{ opacity: 0, x: 16 }}
      animate={{ opacity: 1, x: 0 }}
      exit={{ opacity: 0, x: -10 }}
      transition={{ duration: 0.4, ease: EASE }}
      className="@container overflow-hidden rounded-[4px] border border-rule bg-card"
    >
      <div className="grid @xl:grid-cols-[230px_1fr]">
        {/* Identity panel */}
        <div className="relative overflow-hidden border-b border-rule bg-paper-2 @xl:border-b-0 @xl:border-r">
          <div className="dot-grid absolute inset-0 opacity-60" aria-hidden />
          <div className="relative p-5">
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                {first && <div className="font-condensed text-[18px] font-medium uppercase leading-none text-ink-2">{first}</div>}
                <h2 className="font-condensed text-[40px] font-bold uppercase leading-[0.95] text-ink break-words">{last}</h2>
                <div className="mt-1 text-[13px] text-ink-3">{roleLabel(p.role)}</div>
              </div>
              <button type="button" onClick={onClose} className="-mr-1 -mt-1 rounded p-1.5 text-ink-3 hover:bg-paper-3 hover:text-ink cursor-pointer" aria-label="Close profile">
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="my-6 flex justify-center">
              <Avatar name={p.name} role={p.is_keeper ? 'keeper' : p.role} size={112} className="border-2" />
            </div>
            <dl className="grid grid-cols-2 gap-x-4 gap-y-3 border-t border-rule pt-4">
              {facts.map((f) => (
                <div key={f.k} className="min-w-0">
                  <dt className="font-condensed text-[11px] uppercase tracking-[0.08em] text-ink-3">{f.k}</dt>
                  <dd className="font-condensed text-[16px] font-semibold uppercase leading-tight text-ink break-words">{f.v}</dd>
                </div>
              ))}
            </dl>
          </div>
        </div>

        {/* Key stats */}
        <div className="p-5 sm:p-6">
          <h3 className="font-condensed text-[34px] font-bold uppercase leading-none">Key stats</h3>
          {p.bat_rating == null && p.bowl_rating == null && (
            <Notice tone="info" className="mt-4">
              This player has no {FORMAT_LABEL[format]} rating in the data yet: the ability model is trained only where there is
              enough ball-by-ball history in this format.
            </Notice>
          )}
          <dl className="mt-4 grid grid-cols-2 @md:grid-cols-3">
            {stats.map((st, i) => (
              <div key={st.k} className="border-b border-rule py-3 pr-3">
                <dt className="font-condensed text-[12px] uppercase tracking-[0.06em] text-ink-3">{st.k}</dt>
                <dd className={clsx('font-condensed text-[30px] font-semibold leading-none tnum', st.tone ?? 'text-ink')}>
                  {st.v == null ? '—' : <CountUp value={st.v} format={(v) => (st.d === 0 ? Math.round(v).toLocaleString() : v.toFixed(st.d))} duration={0.8 + i * 0.05} />}
                  {st.note && <span className="mt-0.5 block font-sans text-[10px] font-normal leading-normal text-ink-3">{st.note}</span>}
                </dd>
              </div>
            ))}
          </dl>

          <div className="mt-6 mb-3 flex items-end justify-between gap-3">
            <h3 className="font-condensed text-[22px] font-bold uppercase leading-none">By phase</h3>
            <span className="text-right text-[11px] text-ink-3">recency-weighted · b = weighted balls faced</span>
          </div>
          {phases.length === 0 ? (
            <p className="text-[13px] text-ink-3">No phase breakdown for this format.</p>
          ) : (
            <div className="grid gap-6 @lg:grid-cols-2">
              <PhaseBars title="Batting strike rate" rows={phases.map((r) => ({ label: PHASE_LABEL[r.phase] ?? r.phase, value: r.bat_sr, balls: r.balls }))} max={srMax} digits={1} color="bg-role-bat" />
              <PhaseBars title="Economy rate (lower is better)" rows={phases.map((r) => ({ label: PHASE_LABEL[r.phase] ?? r.phase, value: r.bowl_econ, balls: null }))} max={econMax} digits={2} color="bg-role-bowl" />
            </div>
          )}
          <p className="mt-5 text-[11px] text-ink-3">Career rates are recency-weighted, so recent seasons count for more. Ratings come from the ability model.</p>
        </div>
      </div>
    </motion.article>
  )
}

function PhaseBars({
  title,
  rows,
  max,
  digits,
  color,
}: {
  title: string
  rows: { label: string; value: number | null; balls: number | null }[]
  max: number
  digits: number
  color: string
}) {
  return (
    <div>
      <div className="eyebrow mb-3 text-[10px]">{title}</div>
      <ul className="space-y-3">
        {rows.map((r, i) => (
          <li key={r.label}>
            <div className="mb-1 flex items-baseline justify-between text-[12px]">
              <span className="text-ink-2">{r.label}</span>
              <span className="stat text-ink">
                {r.value != null ? r.value.toFixed(digits) : '—'}
                {r.balls != null && <span className="ml-2 text-ink-3">{r.balls}b</span>}
              </span>
            </div>
            <div className="h-[6px] rounded-full bg-paper-3">
              <motion.div
                className={clsx('h-full rounded-full', color)}
                initial={{ width: 0 }}
                animate={{ width: `${r.value != null ? (r.value / max) * 100 : 0}%` }}
                transition={{ duration: 0.7, ease: EASE, delay: 0.15 + i * 0.08 }}
              />
            </div>
          </li>
        ))}
      </ul>
    </div>
  )
}
