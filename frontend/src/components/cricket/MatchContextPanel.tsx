import { useId } from 'react'
import { useQuery } from '@tanstack/react-query'
import clsx from 'clsx'
import { api } from '../../lib/api'
import Select from '../ui/Select'
import type { Gender, PitchCondition, TossDecision } from '../../lib/api'

export const PITCH_OPTIONS: { value: PitchCondition; label: string; hint: string }[] = [
  { value: 'auto', label: 'Auto (venue history)', hint: "Uses the ground's own learned scoring and wicket tendency, with no manual override." },
  { value: 'balanced', label: 'Balanced', hint: 'No pitch adjustment either way.' },
  { value: 'batting_friendly', label: 'Batting-friendly', hint: 'Flat deck: fewer dots and wickets, more boundaries.' },
  { value: 'bowling_friendly', label: 'Bowling-friendly', hint: 'Livelier deck: more dots and wickets, fewer boundaries.' },
  { value: 'spin_friendly', label: 'Spin-friendly (turning)', hint: 'Extra bite for spinners specifically.' },
  { value: 'seam_friendly', label: 'Seam-friendly (green)', hint: 'Extra bite for pace bowlers specifically.' },
]

const TOSS_OPTIONS: { value: TossDecision | 'auto'; label: string }[] = [
  { value: 'auto', label: 'Undecided' },
  { value: 'bat', label: 'Bat first' },
  { value: 'bowl', label: 'Bowl first' },
]

interface Props {
  format: string
  gender: Gender
  showOpponent?: boolean
  showToss?: boolean
  excludeTeam?: string
  opponentTeam?: string | null
  onOpponentChange?: (team: string | null) => void
  venue: string | null
  onVenueChange: (venueId: string | null) => void
  pitchCondition: PitchCondition
  onPitchChange: (p: PitchCondition) => void
  tossDecision?: TossDecision | null
  onTossChange?: (t: TossDecision | null) => void
  className?: string
}

function Field({ label, children, id }: { label: string; children: React.ReactNode; id: string }) {
  return (
    <div className="min-w-0">
      <label htmlFor={id} className="eyebrow mb-1.5 block">
        {label}
      </label>
      {children}
    </div>
  )
}

export default function MatchContextPanel({
  format,
  gender,
  showOpponent = true,
  showToss = true,
  excludeTeam,
  opponentTeam = null,
  onOpponentChange,
  venue,
  onVenueChange,
  pitchCondition,
  onPitchChange,
  tossDecision = null,
  onTossChange,
  className,
}: Props) {
  const uid = useId()
  // Cached and shared through React Query (same keys as the Players page and
  // TeamLoader), instead of a fresh fetch on every mount of every page.
  const teams =
    useQuery({ queryKey: ['teams', format, gender, 200], queryFn: () => api.listTeams(format, gender, 200), enabled: showOpponent }).data ?? []
  const venues = useQuery({ queryKey: ['venues', format, gender], queryFn: () => api.getVenues(format, gender) }).data ?? []

  const selectedPitch = PITCH_OPTIONS.find((p) => p.value === pitchCondition)
  const cols = 2 + (showOpponent ? 1 : 0) + (showToss ? 1 : 0)

  return (
    <div className={clsx('rounded-[4px] border border-rule bg-card p-4 sm:p-5', className)}>
      <div
        className={clsx(
          'grid gap-4 grid-cols-1 sm:grid-cols-2',
          cols === 4 && 'xl:grid-cols-4',
          cols === 3 && 'xl:grid-cols-3',
        )}
      >
        {showOpponent && (
          <Field label="Opponent" id={`${uid}-opp`}>
            <Select
              id={`${uid}-opp`}
              label="Opponent"
              searchable
              value={opponentTeam ?? ''}
              onChange={(v) => onOpponentChange?.(v || null)}
              options={[
                { value: '', label: 'None (rating-based)', hint: 'Rank XIs on player ratings alone' },
                ...teams.filter((t) => t.team !== excludeTeam).map((t) => ({ value: t.team, label: t.team, meta: `${t.recent_matches}m` })),
              ]}
            />
          </Field>
        )}

        <Field label="Ground" id={`${uid}-venue`}>
          <Select
            id={`${uid}-venue`}
            label="Ground"
            searchable
            value={venue ?? ''}
            onChange={(v) => onVenueChange(v || null)}
            options={[{ value: '', label: 'Any venue' }, ...venues.map((v) => ({ value: v.venue_id, label: v.name, meta: `${v.match_count}m` }))]}
          />
        </Field>

        <Field label="Pitch" id={`${uid}-pitch`}>
          <Select
            id={`${uid}-pitch`}
            label="Pitch"
            value={pitchCondition}
            onChange={(v) => onPitchChange(v as PitchCondition)}
            options={PITCH_OPTIONS.map((p) => ({ value: p.value, label: p.label, hint: p.hint }))}
          />
        </Field>

        {showToss && (
          <Field label="Toss" id={`${uid}-toss`}>
            <Select
              id={`${uid}-toss`}
              label="Toss"
              value={tossDecision ?? 'auto'}
              onChange={(v) => onTossChange?.(v === 'auto' ? null : (v as TossDecision))}
              options={TOSS_OPTIONS.map((t) => ({ value: t.value, label: t.label }))}
            />
          </Field>
        )}
      </div>
      {selectedPitch && <p className="mt-3 text-[12px] text-ink-3">{selectedPitch.hint}</p>}
    </div>
  )
}
