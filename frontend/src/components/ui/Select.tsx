import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { Check, ChevronDown, Search, X } from 'lucide-react'
import clsx from 'clsx'
import { EASE } from './motion'

export interface SelectOption<T extends string = string> {
  value: T
  label: string
  /** Secondary text under the label, e.g. a pitch description. */
  hint?: string
  /** Right-aligned detail, e.g. a match count. */
  meta?: string
}

/**
 * Custom listbox. Opens with a short scale-and-fade, slides a highlight
 * between options, flips upwards near the bottom of the viewport, and is
 * fully keyboard driven (arrows, Home/End, Enter, Escape, type-ahead).
 * Long lists get a filter box.
 */
export default function Select<T extends string = string>({
  id,
  value,
  onChange,
  options,
  placeholder = 'Select…',
  searchable,
  label,
  className,
  size = 'md',
  disabled,
}: {
  id?: string
  value: T | null
  onChange: (v: T) => void
  options: SelectOption<T>[]
  placeholder?: string
  searchable?: boolean
  label?: string
  className?: string
  size?: 'sm' | 'md'
  disabled?: boolean
}) {
  const uid = useId()
  const listId = `${uid}-list`
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const [up, setUp] = useState(false)
  const [alignRight, setAlignRight] = useState(false)
  const root = useRef<HTMLDivElement>(null)
  const button = useRef<HTMLButtonElement>(null)
  const list = useRef<HTMLUListElement>(null)
  const search = useRef<HTMLInputElement>(null)
  const typed = useRef({ text: '', at: 0 })
  const canSearch = searchable ?? options.length > 12

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase()
    return q ? options.filter((o) => o.label.toLowerCase().includes(q) || o.hint?.toLowerCase().includes(q)) : options
  }, [options, query])

  const selected = options.find((o) => o.value === value) ?? null

  const openList = () => {
    if (disabled) return
    const r = button.current?.getBoundingClientRect()
    if (r) {
      const below = window.innerHeight - r.bottom
      setUp(below < 300 && r.top > below)
      setAlignRight(r.left + 420 > window.innerWidth - 12)
    }
    setQuery('')
    const i = options.findIndex((o) => o.value === value)
    setActive(i >= 0 ? i : 0)
    setOpen(true)
  }

  const close = (refocus = true) => {
    setOpen(false)
    if (refocus) button.current?.focus()
  }

  const choose = (o: SelectOption<T>) => {
    onChange(o.value)
    close()
  }

  // Focus the filter or the list once open.
  useEffect(() => {
    if (!open) return
    const t = setTimeout(() => (canSearch ? search.current : list.current)?.focus(), 10)
    return () => clearTimeout(t)
  }, [open, canSearch])

  // Keep the active option in view.
  useLayoutEffect(() => {
    if (!open) return
    list.current?.querySelector<HTMLElement>(`[data-index="${active}"]`)?.scrollIntoView({ block: 'nearest' })
  }, [active, open])

  useEffect(() => setActive(0), [query])

  useEffect(() => {
    if (!open) return
    const onDown = (e: MouseEvent) => {
      if (root.current && !root.current.contains(e.target as Node)) close(false)
    }
    document.addEventListener('mousedown', onDown)
    return () => document.removeEventListener('mousedown', onDown)
  }, [open])

  const onListKey = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      setActive((a) => Math.min(a + 1, shown.length - 1))
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setActive((a) => Math.max(a - 1, 0))
    } else if (e.key === 'Home') {
      e.preventDefault()
      setActive(0)
    } else if (e.key === 'End') {
      e.preventDefault()
      setActive(shown.length - 1)
    } else if (e.key === 'Enter') {
      e.preventDefault()
      if (shown[active]) choose(shown[active])
    } else if (e.key === 'Escape') {
      e.preventDefault()
      close()
    } else if (e.key === 'Tab') {
      close(false)
    } else if (!canSearch && e.key.length === 1 && /\S/.test(e.key)) {
      // Type-ahead: jump to the first option starting with the typed text.
      const now = Date.now()
      typed.current.text = now - typed.current.at > 700 ? e.key : typed.current.text + e.key
      typed.current.at = now
      const i = shown.findIndex((o) => o.label.toLowerCase().startsWith(typed.current.text.toLowerCase()))
      if (i >= 0) setActive(i)
    }
  }

  return (
    <div ref={root} className={clsx('relative', className)}>
      <button
        ref={button}
        id={id}
        type="button"
        disabled={disabled}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? listId : undefined}
        // With no <label for>, name the button "Label: value" so the visible
        // text is part of the accessible name (WCAG 2.5.3).
        aria-label={label && !id ? `${label}: ${selected ? selected.label + (selected.meta ? ` ${selected.meta}` : '') : placeholder}` : undefined}
        onClick={() => (open ? close() : openList())}
        onKeyDown={(e) => {
          // Focus moves into the list a moment after it opens; keys pressed in
          // that gap used to be swallowed by the trigger. Hand them on.
          if (open) {
            if (canSearch && e.key.length === 1) {
              e.preventDefault()
              setQuery((q) => q + e.key)
            } else onListKey(e)
            return
          }
          if (['ArrowDown', 'ArrowUp', 'Enter', ' '].includes(e.key)) {
            e.preventDefault()
            if (!open) openList()
          }
        }}
        className={clsx(
          'group relative flex w-full items-center justify-between gap-2 overflow-hidden rounded-[3px] border bg-card text-left transition-[border-color,box-shadow,background-color] duration-200 cursor-pointer',
          'disabled:cursor-not-allowed disabled:opacity-50',
          size === 'sm' ? 'px-2.5 py-1.5 text-[12px]' : 'px-3 py-[9px] text-[13px]',
          open ? 'border-ink-2 shadow-[0_0_0_3px_color-mix(in_srgb,var(--color-ink)_8%,transparent)]' : 'border-rule hover:border-rule-strong hover:bg-paper-2/50',
        )}
      >
        <span className={clsx('min-w-0 truncate', selected ? 'text-ink' : 'text-ink-4')}>{selected ? selected.label : placeholder}</span>
        <span className="flex shrink-0 items-center gap-2">
          {selected?.meta && <span className="stat hidden text-[11px] text-ink-3 sm:inline"> {selected.meta}</span>}
          <motion.span animate={{ rotate: open ? 180 : 0 }} transition={{ duration: 0.25, ease: EASE }} className="text-ink-3 group-hover:text-ink">
            <ChevronDown className="h-3.5 w-3.5" />
          </motion.span>
        </span>
        <span
          aria-hidden
          className={clsx(
            'pointer-events-none absolute inset-x-0 bottom-0 h-[2px] origin-center bg-oxblood transition-transform duration-300 ease-[cubic-bezier(0.22,1,0.36,1)]',
            open ? 'scale-x-100' : 'scale-x-0',
          )}
        />
      </button>

      <AnimatePresence>
        {open && (
          <motion.div
            initial={{ opacity: 0, y: up ? 6 : -6, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: up ? 4 : -4, scale: 0.985, transition: { duration: 0.14 } }}
            transition={{ duration: 0.22, ease: EASE }}
            style={{ transformOrigin: up ? 'bottom center' : 'top center' }}
            className={clsx(
              'absolute z-40 w-max min-w-full max-w-[min(420px,calc(100vw-24px))] overflow-hidden rounded-[4px] border border-rule bg-card shadow-[0_24px_48px_-20px_rgba(0,0,0,0.45),0_2px_6px_rgba(0,0,0,0.08)]',
              up ? 'bottom-full mb-1.5' : 'top-full mt-1.5',
              alignRight ? 'right-0' : 'left-0',
            )}
          >
            {canSearch && (
              <div className="relative border-b border-rule">
                <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-4" />
                <input
                  ref={search}
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  onKeyDown={onListKey}
                  placeholder="Type to filter"
                  aria-label="Filter options"
                  aria-controls={listId}
                  aria-activedescendant={shown[active] ? `${uid}-o-${active}` : undefined}
                  className="w-full bg-transparent py-2.5 pl-8 pr-8 text-[13px] text-ink placeholder:text-ink-4 focus:outline-none"
                />
                {query && (
                  <button
                    type="button"
                    onClick={() => {
                      setQuery('')
                      search.current?.focus()
                    }}
                    className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-1 text-ink-4 hover:text-ink cursor-pointer"
                    aria-label="Clear filter"
                  >
                    <X className="h-3 w-3" />
                  </button>
                )}
              </div>
            )}
            <ul
              ref={list}
              id={listId}
              role="listbox"
              tabIndex={-1}
              aria-label={label}
              aria-activedescendant={!canSearch && shown[active] ? `${uid}-o-${active}` : undefined}
              onKeyDown={canSearch ? undefined : onListKey}
              className="max-h-[min(300px,50vh)] overflow-y-auto overscroll-contain py-1 focus:outline-none"
            >
              {shown.length === 0 && <li className="px-3 py-6 text-center text-[12px] text-ink-3">No matches</li>}
              {shown.map((o, i) => {
                const isSel = o.value === value
                const isActive = i === active
                return (
                  <motion.li
                    key={o.value}
                    id={`${uid}-o-${i}`}
                    data-index={i}
                    role="option"
                    aria-selected={isSel}
                    initial={{ opacity: 0, x: -4 }}
                    animate={{ opacity: 1, x: 0 }}
                    transition={{ duration: 0.2, delay: Math.min(i, 10) * 0.015 }}
                    // Only real pointer movement moves the highlight: a cursor resting
                    // over the list (or the list scrolling under it) used to steal the
                    // active option from keyboard and type-ahead navigation.
                    onMouseMove={(e) => (e.movementX || e.movementY) && active !== i && setActive(i)}
                    onMouseDown={(e) => e.preventDefault()}
                    onClick={() => choose(o)}
                    className="relative mx-1 flex cursor-pointer items-start gap-2.5 rounded-[3px] px-2.5 py-2"
                  >
                    {isActive && (
                      <motion.span
                        layoutId={`${uid}-hl`}
                        className="absolute inset-0 rounded-[3px] bg-ink/[0.07]"
                        transition={{ type: 'spring', stiffness: 600, damping: 42 }}
                      />
                    )}
                    {isSel && <span aria-hidden className="absolute left-0 top-1.5 bottom-1.5 w-[2px] rounded-full bg-oxblood" />}
                    <span className="relative min-w-0 flex-1">
                      <span className={clsx('block text-[13px] leading-snug', isSel ? 'font-medium text-ink' : 'text-ink-2')}>{o.label}</span>
                      {o.hint && <span className="mt-0.5 block max-w-[300px] text-[11px] leading-snug text-ink-3">{o.hint}</span>}
                    </span>
                    {o.meta && <span className="stat relative shrink-0 pt-px text-[11px] text-ink-3">{o.meta}</span>}
                    <span className="relative w-3.5 shrink-0 pt-0.5">
                      <AnimatePresence>
                        {isSel && (
                          <motion.span initial={{ scale: 0, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} exit={{ scale: 0, opacity: 0 }} className="block text-oxblood">
                            <Check className="h-3.5 w-3.5" />
                          </motion.span>
                        )}
                      </AnimatePresence>
                    </span>
                  </motion.li>
                )
              })}
            </ul>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}
