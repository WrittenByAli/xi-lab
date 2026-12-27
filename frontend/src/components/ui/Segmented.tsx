import { useId } from 'react'
import { motion } from 'framer-motion'
import clsx from 'clsx'

interface Option<T extends string> {
  value: T
  label: React.ReactNode
}

/** Segmented control with a sliding ink indicator. */
export default function Segmented<T extends string>({
  options,
  value,
  onChange,
  size = 'md',
  label,
  className,
}: {
  options: readonly Option<T>[]
  value: T
  onChange: (v: T) => void
  size?: 'sm' | 'md'
  label?: string
  className?: string
}) {
  const id = useId()
  return (
    <div
      role="radiogroup"
      aria-label={label}
      className={clsx('inline-flex items-center rounded-[3px] border border-rule bg-card p-0.5', className)}
    >
      {options.map((o) => {
        const active = o.value === value
        return (
          <button
            key={o.value}
            type="button"
            role="radio"
            aria-checked={active}
            onClick={() => onChange(o.value)}
            className={clsx(
              'relative cursor-pointer rounded-[2px] font-medium transition-colors duration-150',
              size === 'sm' ? 'px-2.5 py-1 text-[11px]' : 'px-3.5 py-1.5 text-[12px]',
              active ? 'text-paper' : 'text-ink-2 hover:text-ink',
            )}
          >
            {active && (
              <motion.span
                layoutId={`seg-${id}`}
                className="absolute inset-0 rounded-[2px] bg-ink"
                transition={{ type: 'spring', stiffness: 500, damping: 40 }}
              />
            )}
            <span className="relative">{o.label}</span>
          </button>
        )
      })}
    </div>
  )
}
