import { useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { AnimatePresence, motion } from 'framer-motion'
import { ChevronDown, Loader2 } from 'lucide-react'
import clsx from 'clsx'
import { api } from '../../lib/api'
import type { Gender, TeamSquad } from '../../lib/api'
import Segmented from '../ui/Segmented'
import Skeleton from '../ui/Skeleton'
import Input from '../ui/Input'
import { EASE } from '../ui/motion'

/**
 * "Load a squad" popover: lists teams in the data for this format and
 * gender, with a current-versus-all-time scope, and hands back the squad.
 */
export default function TeamLoader({
  format,
  gender,
  onLoad,
  onError,
  label = 'Load squad',
  align = 'left',
  className,
}: {
  format: string
  gender: Gender
  onLoad: (squad: TeamSquad) => void
  onError?: (msg: string) => void
  label?: string
  align?: 'left' | 'right'
  className?: string
}) {
  const [open, setOpen] = useState(false)
  const [filter, setFilter] = useState('')
  const [busy, setBusy] = useState('')
  const [scope, setScope] = useState<'current' | 'all_time'>('current')
  const root = useRef<HTMLDivElement>(null)

  const list = useQuery({ queryKey: ['teams', format, gender, 200], queryFn: () => api.listTeams(format, gender, 200), enabled: open })
  const teams = list.data ?? []
  const loading = list.isLoading
  const failed = open && list.isError

  useEffect(() => {
    if (failed) onError?.('Could not load the team list from the API.')
    // onError is a callback prop; re-running on its identity is not wanted
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [failed])

  useEffect(() => {
    if (!open) return
    const onDown = (e: MouseEvent) => {
      if (root.current && !root.current.contains(e.target as Node)) setOpen(false)
    }
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  const load = async (team: string) => {
    setBusy(team)
    try {
      const data = await api.getSquad(team, format, gender, scope === 'all_time')
      onLoad(data)
      setOpen(false)
    } catch {
      onError?.(`Could not load the ${team} squad.`)
    }
    setBusy('')
  }

  const shown = filter ? teams.filter((t) => t.team.toLowerCase().includes(filter.toLowerCase())) : teams

  return (
    <div ref={root} className={clsx('relative', className)}>
      <button
        type="button"
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={() => setOpen((o) => !o)}
        className="inline-flex w-full items-center justify-between gap-2 rounded-[3px] border border-ink bg-card px-3.5 py-2.5 text-[13px] font-medium text-ink transition-colors hover:bg-paper-2 cursor-pointer"
      >
        {label}
        <ChevronDown className={clsx('h-3.5 w-3.5 transition-transform', open && 'rotate-180')} />
      </button>
      <AnimatePresence>
        {open && (
          <motion.div
            role="dialog"
            aria-label="Choose a team"
            initial={{ opacity: 0, y: -6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -6 }}
            transition={{ duration: 0.2, ease: EASE }}
            className={clsx(
              'absolute z-30 mt-1.5 w-[min(360px,calc(100vw-2.5rem))] rounded-[4px] border border-rule bg-card shadow-[0_18px_40px_-18px_rgba(23,23,19,0.35)]',
              align === 'right' ? 'right-0' : 'left-0',
            )}
          >
            <div className="space-y-2.5 border-b border-rule p-3">
              <Segmented
                size="sm"
                className="w-full [&>button]:flex-1"
                options={[
                  { value: 'current', label: 'Current squad' },
                  { value: 'all_time', label: 'All-time' },
                ]}
                value={scope}
                onChange={setScope}
                label="Squad scope"
              />
              <Input
                autoFocus
                icon
                placeholder="Filter teams"
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
                onClear={() => setFilter('')}
                aria-label="Filter teams"
              />
            </div>
            <ul className="max-h-72 overflow-y-auto py-1">
              {loading &&
                Array.from({ length: 6 }).map((_, i) => (
                  <li key={i} className="px-3 py-1.5">
                    <Skeleton className="h-7" />
                  </li>
                ))}
              {!loading && shown.length === 0 && (
                <li className="px-4 py-6 text-center text-[13px] text-ink-3">{list.isError ? 'Could not load the teams.' : 'No teams found'}</li>
              )}
              {!loading &&
                shown.map((t) => (
                  <li key={t.team}>
                    <button
                      type="button"
                      disabled={!!busy}
                      onClick={() => load(t.team)}
                      className="flex w-full items-center justify-between gap-3 px-4 py-2 text-left text-[13px] text-ink hover:bg-paper-2 disabled:opacity-60 cursor-pointer"
                    >
                      <span className="truncate font-medium">{t.team}</span>
                      <span className="flex shrink-0 items-center gap-2 text-[11px] text-ink-3 tnum">
                        {busy === t.team ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <>
                            {t.recent_matches} matches · {t.squad_size} players
                          </>
                        )}
                      </span>
                    </button>
                  </li>
                ))}
            </ul>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}
