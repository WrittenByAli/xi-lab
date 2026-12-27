import { AnimatePresence, motion } from 'framer-motion'
import { X } from 'lucide-react'
import clsx from 'clsx'
import type { Gender, PlayerIn, PlayerSearchResult } from '../../lib/api'
import { roleLabel, squadPlayerToPlayerIn } from '../../lib/players'
import Avatar from '../ui/Avatar'
import Badge, { roleBadgeVariant } from '../ui/Badge'
import { EASE } from '../ui/motion'
import TeamLoader from './TeamLoader'
import PlayerSearch from './PlayerSearch'

/** One XI being assembled: a loader, a name search and the eleven. */
export default function TeamPanel({
  label,
  teamName,
  swatch,
  team,
  format,
  gender,
  onAdd,
  onRemove,
  onLoad,
  onClear,
  onError,
  footer,
  highlightIds,
}: {
  label: string
  teamName: string | null
  swatch: string // tailwind bg class
  team: PlayerIn[]
  format: string
  gender: Gender
  onAdd: (p: PlayerSearchResult) => void
  onRemove: (id: string) => void
  onLoad: (players: PlayerIn[], name: string) => void
  onClear: () => void
  onError?: (msg: string) => void
  footer?: React.ReactNode
  /** Ids to mark as differing from another XI. */
  highlightIds?: Set<string>
}) {
  const full = team.length >= 11
  return (
    <div className="flex min-w-0 flex-col rounded-[4px] border border-rule bg-card">
      <div className="border-b border-rule p-4">
        <div className="flex items-center justify-between gap-3">
          <div className="eyebrow flex items-center gap-2">
            <span className={clsx('h-2.5 w-2.5 rounded-full', swatch)} />
            {label}
          </div>
          <span className={clsx('stat text-[12px]', full ? 'text-pitch' : 'text-ink-3')}>{team.length}/11</span>
        </div>
        <div className="mt-1 truncate font-display text-[24px] leading-tight">{teamName ?? (team.length ? 'Custom XI' : 'Empty')}</div>
        <div className="mt-3 grid gap-2 sm:grid-cols-[auto_1fr]">
          <TeamLoader
            format={format}
            gender={gender}
            label="Load"
            onError={onError}
            onLoad={(s) => onLoad(s.players.slice(0, 11).map(squadPlayerToPlayerIn), s.team)}
          />
          <PlayerSearch placeholder={full ? 'XI is full' : 'Add by name'} disabled={full} excludeIds={team.map((p) => p.player_id)} onPick={onAdd} />
        </div>
      </div>
      <ol className="min-h-[120px] flex-1 divide-y divide-rule/70 px-2 py-1">
        <AnimatePresence initial={false}>
          {team.map((p, i) => (
            <motion.li
              key={p.player_id}
              layout
              initial={{ opacity: 0, x: -8 }}
              animate={{ opacity: 1, x: 0 }}
              exit={{ opacity: 0, x: 8, transition: { duration: 0.15 } }}
              transition={{ duration: 0.3, ease: EASE }}
              className={clsx('group flex items-center gap-2.5 px-2 py-1.5', highlightIds?.has(p.player_id) && 'bg-oxblood-soft')}
            >
              <span className="stat w-4 text-right text-[10px] text-ink-4">{i + 1}</span>
              <Avatar name={p.name} role={p.is_keeper ? 'keeper' : p.role} size={26} />
              <span className="min-w-0 flex-1 truncate text-[13px] text-ink">{p.name}</span>
              <Badge variant={roleBadgeVariant(p.is_keeper ? 'keeper' : p.role)} className="hidden sm:inline-flex">
                {p.is_keeper ? 'WK' : roleLabel(p.role)}
              </Badge>
              <button
                type="button"
                onClick={() => onRemove(p.player_id)}
                className="rounded p-1 text-ink-4 hover:text-oxblood sm:opacity-0 sm:group-hover:opacity-100 focus:opacity-100 cursor-pointer"
                aria-label={`Remove ${p.name}`}
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </motion.li>
          ))}
        </AnimatePresence>
        {team.length === 0 && <li className="px-2 py-8 text-center text-[13px] text-ink-3">Load a team or add eleven players.</li>}
      </ol>
      <div className="flex items-center justify-between gap-2 border-t border-rule px-4 py-2.5">
        {footer ?? <span />}
        {team.length > 0 && (
          <button type="button" onClick={onClear} className="text-[12px] text-ink-3 hover:text-oxblood cursor-pointer">
            Clear
          </button>
        )}
      </div>
    </div>
  )
}
