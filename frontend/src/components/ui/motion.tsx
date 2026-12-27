import { useEffect, useRef, useState, type ReactNode } from 'react'
import { animate, motion, useInView, useReducedMotion, type Variants } from 'framer-motion'

export const EASE = [0.22, 1, 0.36, 1] as const

export const fadeUp: Variants = {
  hidden: { opacity: 0, y: 14 },
  show: { opacity: 1, y: 0, transition: { duration: 0.55, ease: EASE } },
}

export const stagger = (gap = 0.06, delay = 0): Variants => ({
  hidden: {},
  show: { transition: { staggerChildren: gap, delayChildren: delay } },
})

/** Fades and lifts its children in once they scroll into view. */
export function Reveal({
  children,
  className,
  delay = 0,
  as = 'div',
}: {
  children: ReactNode
  className?: string
  delay?: number
  as?: 'div' | 'section' | 'li' | 'article'
}) {
  const Comp = motion[as]
  return (
    <Comp
      className={className}
      initial="hidden"
      whileInView="show"
      viewport={{ once: true, margin: '-40px' }}
      variants={{
        hidden: { opacity: 0, y: 14 },
        show: { opacity: 1, y: 0, transition: { duration: 0.6, ease: EASE, delay } },
      }}
    >
      {children}
    </Comp>
  )
}

/** Container that staggers motion children using the fadeUp variant. */
export function Stagger({
  children,
  className,
  gap = 0.06,
  delay = 0,
}: {
  children: ReactNode
  className?: string
  gap?: number
  delay?: number
}) {
  return (
    <motion.div
      className={className}
      initial="hidden"
      whileInView="show"
      viewport={{ once: true, margin: '-40px' }}
      variants={stagger(gap, delay)}
    >
      {children}
    </motion.div>
  )
}

export function StaggerItem({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <motion.div className={className} variants={fadeUp}>
      {children}
    </motion.div>
  )
}

/** Heading whose words rise in one after another. */
export function AnimatedHeading({
  text,
  className,
  as = 'h1',
  delay = 0,
}: {
  text: string
  className?: string
  as?: 'h1' | 'h2'
  delay?: number
}) {
  const reduce = useReducedMotion()
  const Tag = as
  const words = text.split(' ')
  if (reduce) return <Tag className={className}>{text}</Tag>
  return (
    <Tag className={className} aria-label={text}>
      {words.map((w, i) => (
        <span key={i} aria-hidden className="inline-block overflow-hidden align-bottom pb-[0.08em] -mb-[0.08em]">
          <motion.span
            className="inline-block"
            initial={{ y: '105%' }}
            animate={{ y: 0 }}
            transition={{ duration: 0.75, ease: EASE, delay: delay + i * 0.06 }}
          >
            {w}
            {i < words.length - 1 ? '\u00a0' : ''}
          </motion.span>
        </span>
      ))}
    </Tag>
  )
}

/**
 * Counts from the previous value to `value` when it comes into view.
 * Renders the final value straight away under reduced motion.
 */
export function CountUp({
  value,
  format = (v) => v.toFixed(0),
  duration = 1.1,
  className,
}: {
  value: number | null | undefined
  format?: (v: number) => string
  duration?: number
  className?: string
}) {
  const ref = useRef<HTMLSpanElement>(null)
  const inView = useInView(ref, { once: true })
  const reduce = useReducedMotion()
  const from = useRef(0)
  const [shown, setShown] = useState<number | null>(null)

  useEffect(() => {
    if (value == null || Number.isNaN(value)) return
    if (reduce || !inView) {
      if (reduce) {
        setShown(value)
        from.current = value
      }
      return
    }
    const controls = animate(from.current, value, {
      duration,
      ease: EASE,
      onUpdate: (v) => setShown(v),
    })
    from.current = value
    return () => controls.stop()
  }, [value, inView, reduce, duration])

  return (
    <span ref={ref} className={className}>
      {value == null || Number.isNaN(value) ? '—' : format(shown ?? (reduce ? value : 0))}
    </span>
  )
}

/** A bar that grows to `fraction` (0..1) of its track. */
export function GrowBar({
  fraction,
  className,
  trackClassName = 'bg-paper-3',
  delay = 0,
  height = 'h-1.5',
}: {
  fraction: number
  className?: string
  trackClassName?: string
  delay?: number
  height?: string
}) {
  const f = Math.max(0, Math.min(1, Number.isFinite(fraction) ? fraction : 0))
  return (
    <div className={`${height} w-full overflow-hidden rounded-full ${trackClassName}`}>
      <motion.div
        className={`h-full rounded-full ${className ?? 'bg-ink'}`}
        initial={{ width: 0 }}
        animate={{ width: `${f * 100}%` }}
        transition={{ duration: 0.8, ease: EASE, delay }}
      />
    </div>
  )
}
