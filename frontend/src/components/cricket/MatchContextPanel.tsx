import { useEffect, useId, useState } from 'react'
import clsx from 'clsx'
import { api } from '../../lib/api'
import type { Gender, PitchCondition, TossDecision, TeamSummary, Venue } from '../../lib/api'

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
      <label htmlFor={id} className="eyebrow block mb-1.5">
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
  const [teams, setTeams] = useState<TeamSummary[]>([])
  const [venues, setVenues] = useState<Venue[]>([])

  useEffect(() => {
    if (!showOpponent) return
    api.listTeams(format, gender, 200).then(setTeams).catch(() => setTeams([]))
  }, [format, gender, showOpponent])

  useEffect(() => {
    api.getVenues(format, gender).then(setVenues).catch(() => setVenues([]))
  }, [format, gender])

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
            <select
              id={`${uid}-opp`}
              className="field"
              value={opponentTeam ?? ''}
              onChange={(e) => onOpponentChange?.(e.target.value || null)}
            >
              <option value="">None (rating-based)</option>
              {teams
                .filter((t) => t.team !== excludeTeam)
                .map((t) => (
                  <option key={t.team} value={t.team}>
                    {t.team}
                  </option>
                ))}
            </select>
          </Field>
        )}

        <Field label="Ground" id={`${uid}-venue`}>
          <select
            id={`${uid}-venue`}
            className="field"
            value={venue ?? ''}
            onChange={(e) => onVenueChange(e.target.value || null)}
          >
            <option value="">Any venue</option>
            {venues.map((v) => (
              <option key={v.venue_id} value={v.venue_id}>
                {v.name} ({v.match_count})
              </option>
            ))}
          </select>
        </Field>

        <Field label="Pitch" id={`${uid}-pitch`}>
          <select
            id={`${uid}-pitch`}
            className="field"
            value={pitchCondition}
            onChange={(e) => onPitchChange(e.target.value as PitchCondition)}
          >
            {PITCH_OPTIONS.map((p) => (
              <option key={p.value} value={p.value}>
                {p.label}
              </option>
            ))}
          </select>
        </Field>

        {showToss && (
          <Field label="Toss" id={`${uid}-toss`}>
            <select
              id={`${uid}-toss`}
              className="field"
              value={tossDecision ?? 'auto'}
              onChange={(e) => onTossChange?.(e.target.value === 'auto' ? null : (e.target.value as TossDecision))}
            >
              {TOSS_OPTIONS.map((t) => (
                <option key={t.value} value={t.value}>
                  {t.label}
                </option>
              ))}
            </select>
          </Field>
        )}
      </div>
      {selectedPitch && <p className="mt-3 text-[12px] text-ink-3">{selectedPitch.hint}</p>}
    </div>
  )
}
