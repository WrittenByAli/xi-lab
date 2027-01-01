import { useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { animate, motion, useReducedMotion, type Variants } from 'framer-motion'

export const EASE = [0.22, 1, 0.36, 1] as const

export const fadeUp: Variants = {
  hidden: { opacity: 0, y: 26, rotateX: 16, transformPerspective: 900 },
  show: { opacity: 1, y: 0, rotateX: 0, transition: { duration: 0.7, ease: EASE } },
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
        hidden: { opacity: 0, y: 30, rotateX: 9, transformPerspective: 1100 },
        show: { opacity: 1, y: 0, rotateX: 0, transition: { duration: 0.75, ease: EASE, delay } },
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
  const reduce = useReducedMotion()
  const from = useRef(0)
  const last = useRef(0)
  // null means "show the real value". The DOM therefore always holds the true
  // number unless a count is running on screen: before, a figure that was
  // below the fold read 0 (and was announced as 0 by aria-live regions)
  // until it was scrolled into view.
  const [shown, setShown] = useState<number | null>(null)

  useLayoutEffect(() => {
    if (value == null || Number.isNaN(value)) return
    const el = ref.current
    const r = el?.getBoundingClientRect()
    const visible = !!r && r.bottom > 0 && r.top < window.innerHeight && r.right > 0 && r.left < window.innerWidth
    if (reduce || !visible) {
      from.current = value
      setShown(null)
      return
    }
    const start = from.current
    last.current = start
    setShown(start)
    const controls = animate(start, value, {
      duration,
      ease: EASE,
      onUpdate: (v) => {
        last.current = v
        setShown(v)
      },
      onComplete: () => {
        from.current = value
        setShown(null)
      },
    })
    return () => {
      controls.stop()
      // Resume from wherever the count had got to (also keeps StrictMode's
      // mount-unmount-mount from skipping the animation in development).
      from.current = last.current
    }
  }, [value, reduce, duration])

  return (
    <span ref={ref} className={className}>
      {value == null || Number.isNaN(value) ? '—' : format(shown ?? value)}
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
