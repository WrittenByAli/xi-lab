import { useId } from 'react'
import { motion } from 'framer-motion'
import clsx from 'clsx'

/** Switch with a spring-loaded knob; a real checkbox underneath for
 *  forms and assistive tech. */
export default function Toggle({
  checked,
  onChange,
  label,
  className,
}: {
  checked: boolean
  onChange: (v: boolean) => void
  label: React.ReactNode
  className?: string
}) {
  const id = useId()
  return (
    <label htmlFor={id} className={clsx('group inline-flex cursor-pointer select-none items-center gap-2.5 text-[12px] text-ink-2', className)}>
      <input id={id} type="checkbox" role="switch" className="peer sr-only" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      <span
        aria-hidden
        className={clsx(
          'relative inline-flex h-[18px] w-8 shrink-0 items-center rounded-full border transition-colors duration-200',
          'peer-focus-visible:ring-2 peer-focus-visible:ring-oxblood peer-focus-visible:ring-offset-2 peer-focus-visible:ring-offset-paper',
          checked ? 'border-oxblood bg-oxblood' : 'border-rule-strong bg-paper-3 group-hover:border-ink-3',
        )}
      >
        <motion.span
          className={clsx('absolute h-3 w-3 rounded-full shadow-sm', checked ? 'bg-paper' : 'bg-ink-3')}
          animate={{ x: checked ? 15 : 2 }}
          transition={{ type: 'spring', stiffness: 700, damping: 34 }}
        />
      </span>
      <span className="group-hover:text-ink transition-colors">{label}</span>
    </label>
  )
}
