import { useEffect, useId, useRef, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { Plus } from 'lucide-react'
import { api } from '../../lib/api'
import type { PlayerSearchResult } from '../../lib/api'
import { batHandLabel, bowlTypeLabel } from '../../lib/players'
import Input from '../ui/Input'
import { EASE } from '../ui/motion'

/** Debounced name search over the player register, as a combobox. */
export default function PlayerSearch({
  onPick,
  excludeIds = [],
  placeholder = 'Search players by name',
  disabled,
}: {
  onPick: (p: PlayerSearchResult) => void
  excludeIds?: string[]
  placeholder?: string
  disabled?: boolean
}) {
  const listId = useId()
  const [q, setQ] = useState('')
  const [results, setResults] = useState<PlayerSearchResult[]>([])
  const [active, setActive] = useState(0)
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined)
  const exclude = excludeIds.join('|')

  useEffect(() => {
    if (timer.current) clearTimeout(timer.current)
    if (q.trim().length < 2) {
      setResults([])
      return
    }
    timer.current = setTimeout(async () => {
      try {
        const r = await api.searchPlayers(q.trim())
        const ex = new Set(exclude ? exclude.split('|') : [])
        setResults(r.filter((p) => !ex.has(p.player_id)))
        setActive(0)
      } catch {
        setResults([])
      }
    }, 200)
    return () => {
      if (timer.current) clearTimeout(timer.current)
    }
  }, [q, exclude])

  const pick = (p: PlayerSearchResult) => {
    onPick(p)
    setQ('')
    setResults([])
  }

  const shown = results.slice(0, 8)

  return (
    <div className="relative">
      <Input
        icon
        role="combobox"
        aria-expanded={shown.length > 0}
        aria-controls={listId}
        aria-autocomplete="list"
        placeholder={placeholder}
        value={q}
        disabled={disabled}
        onChange={(e) => setQ(e.target.value)}
        onClear={() => setQ('')}
        onKeyDown={(e) => {
          if (!shown.length) return
          if (e.key === 'ArrowDown') {
            e.preventDefault()
            setActive((a) => (a + 1) % shown.length)
          } else if (e.key === 'ArrowUp') {
            e.preventDefault()
            setActive((a) => (a - 1 + shown.length) % shown.length)
          } else if (e.key === 'Enter') {
            e.preventDefault()
            pick(shown[active])
          } else if (e.key === 'Escape') {
            setResults([])
          }
        }}
      />
      <AnimatePresence>
        {shown.length > 0 && (
          <motion.ul
            id={listId}
            role="listbox"
            initial={{ opacity: 0, y: -4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -4 }}
            transition={{ duration: 0.18, ease: EASE }}
            className="absolute z-30 mt-1 max-h-72 w-full overflow-y-auto rounded-[4px] border border-rule bg-card py-1 shadow-[0_18px_40px_-18px_rgba(23,23,19,0.35)]"
          >
            {shown.map((p, i) => {
              const meta = [batHandLabel(p.bat_hand), bowlTypeLabel(p.bowl_type), p.is_keeper ? 'Keeper' : null].filter(Boolean)
              return (
                <li key={p.player_id} role="option" aria-selected={i === active}>
                  <button
                    type="button"
                    onMouseMove={(e) => (e.movementX || e.movementY) && active !== i && setActive(i)}
                    onClick={() => pick(p)}
                    className="relative flex w-full items-center gap-3 px-3.5 py-2 text-left cursor-pointer"
                  >
                    {i === active && (
                      <motion.span layoutId={`${listId}-hl`} className="absolute inset-x-1 inset-y-0 rounded-[3px] bg-ink/[0.07]" transition={{ type: 'spring', stiffness: 600, damping: 42 }} />
                    )}
                    <Plus className="relative h-3.5 w-3.5 shrink-0 text-oxblood" />
                    <span className="relative min-w-0 flex-1">
                      <span className="block truncate text-[13px] text-ink">
                        <Highlight text={p.name} query={q.trim()} />
                      </span>
                      {meta.length > 0 && <span className="block truncate text-[11px] text-ink-3">{meta.join(' · ')}</span>}
                    </span>
                  </button>
                </li>
              )
            })}
          </motion.ul>
        )}
      </AnimatePresence>
    </div>
  )
}

/** Emphasises the part of a name that matches the query. */
function Highlight({ text, query }: { text: string; query: string }) {
  const i = query ? text.toLowerCase().indexOf(query.toLowerCase()) : -1
  if (i < 0) return <>{text}</>
  return (
    <>
      {text.slice(0, i)}
      <mark className="bg-transparent font-semibold text-oxblood">{text.slice(i, i + query.length)}</mark>
      {text.slice(i + query.length)}
    </>
  )
}
