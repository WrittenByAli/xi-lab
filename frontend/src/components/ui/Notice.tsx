import clsx from 'clsx'
import { AlertTriangle, Info, XCircle } from 'lucide-react'

type Tone = 'info' | 'caution' | 'error'

const tones: Record<Tone, { box: string; icon: typeof Info }> = {
  info: { box: 'border-rule bg-paper-2/60 text-ink-2', icon: Info },
  caution: { box: 'border-caution/30 bg-caution-soft text-ink', icon: AlertTriangle },
  error: { box: 'border-oxblood/30 bg-oxblood-soft text-ink', icon: XCircle },
}

export default function Notice({
  tone = 'info',
  title,
  children,
  className,
}: {
  tone?: Tone
  title?: React.ReactNode
  children?: React.ReactNode
  className?: string
}) {
  const { box, icon: Icon } = tones[tone]
  return (
    <div role={tone === 'error' ? 'alert' : 'status'} className={clsx('flex gap-3 rounded-[3px] border px-4 py-3', box, className)}>
      <Icon
        className={clsx(
          'mt-0.5 h-4 w-4 shrink-0',
          tone === 'caution' && 'text-caution',
          tone === 'error' && 'text-oxblood',
          tone === 'info' && 'text-ink-3',
        )}
      />
      <div className="min-w-0 text-[13px] leading-relaxed">
        {title && <div className="font-semibold text-ink">{title}</div>}
        {children}
      </div>
    </div>
  )
}

export function EmptyState({
  title,
  children,
  icon,
  className,
}: {
  title: React.ReactNode
  children?: React.ReactNode
  icon?: React.ReactNode
  className?: string
}) {
  return (
    <div className={clsx('flex flex-col items-center justify-center text-center px-6 py-12', className)}>
      {icon && <div className="mb-4 text-ink-4">{icon}</div>}
      <div className="font-display text-[22px] text-ink">{title}</div>
      {children && <div className="mt-2 max-w-sm text-[13px] leading-relaxed text-ink-3">{children}</div>}
    </div>
  )
}

/** Turns an API error into a short sentence. */
export function apiErrorText(e: unknown, fallback: string): string {
  if (!(e instanceof Error)) return fallback
  if (/^50[234]/.test(e.message) || /Failed to fetch/i.test(e.message))
    return 'The XI-Lab API is not reachable. Start it on port 8000 and try again.'
  const m = e.message.match(/"detail"\s*:\s*"([^"]+)"/)
  if (m) return m[1]
  return e.message.length > 200 ? fallback : e.message
}
