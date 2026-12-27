import clsx from 'clsx'
import { CountUp } from './motion'

interface StatCardProps {
  label: string
  /** Numeric values count up; strings render as given. */
  value: number | string | null | undefined
  format?: (v: number) => string
  sub?: React.ReactNode
  trend?: 'up' | 'down' | 'neutral'
  className?: string
  size?: 'md' | 'lg'
}

export default function StatCard({ label, value, format, sub, trend, className, size = 'md' }: StatCardProps) {
  return (
    <div className={clsx('flex flex-col gap-2 py-4 border-t border-ink', className)}>
      <span className="eyebrow">{label}</span>
      <span
        className={clsx(
          'font-display leading-none text-ink tnum',
          size === 'lg' ? 'text-[44px] sm:text-[52px]' : 'text-[34px] sm:text-[38px]',
        )}
      >
        {typeof value === 'number' ? <CountUp value={value} format={format} /> : (value ?? '—')}
      </span>
      {sub && (
        <span
          className={clsx(
            'text-[12px]',
            trend === 'up' && 'text-pitch',
            trend === 'down' && 'text-oxblood',
            (!trend || trend === 'neutral') && 'text-ink-3',
          )}
        >
          {sub}
        </span>
      )}
    </div>
  )
}
