import clsx from 'clsx'

interface CardProps {
  children: React.ReactNode
  className?: string
  padding?: 'none' | 'sm' | 'md' | 'lg'
  hover?: boolean
  tone?: 'card' | 'paper' | 'ink'
}

const paddings = {
  none: '',
  sm: 'p-4',
  md: 'p-5 sm:p-6',
  lg: 'p-6 sm:p-8',
}

const tones = {
  card: 'bg-card border border-rule',
  paper: 'bg-paper-2/60 border border-rule',
  ink: 'bg-ink text-paper border border-ink',
}

/** Flat panel with a hairline border; small radius on purpose. */
export default function Card({ children, className, padding = 'md', hover, tone = 'card' }: CardProps) {
  return (
    <div
      className={clsx(
        'rounded-[4px]',
        tones[tone],
        paddings[padding],
        hover && 'transition-colors duration-200 hover:border-ink-3',
        className,
      )}
    >
      {children}
    </div>
  )
}

export function CardHeader({
  title,
  kicker,
  action,
  className,
}: {
  title: React.ReactNode
  kicker?: React.ReactNode
  action?: React.ReactNode
  className?: string
}) {
  return (
    <div className={clsx('flex items-start justify-between gap-4 mb-4', className)}>
      <div className="min-w-0">
        {kicker && <div className="eyebrow mb-1">{kicker}</div>}
        <h3 className="font-display text-[22px] leading-tight text-ink">{title}</h3>
      </div>
      {action && <div className="shrink-0">{action}</div>}
    </div>
  )
}

export function CardTitle({ children, className }: { children: React.ReactNode; className?: string }) {
  return <h3 className={clsx('eyebrow', className)}>{children}</h3>
}
