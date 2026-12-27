import clsx from 'clsx'
import { initials, roleGroup } from '../../lib/players'

const ring: Record<string, string> = {
  bat: 'border-role-bat/40 text-role-bat',
  bowl: 'border-role-bowl/40 text-role-bowl',
  allround: 'border-role-allround/45 text-role-allround',
  keeper: 'border-role-keeper/40 text-role-keeper',
}

/** Monogram avatar. The project has no licensed player photos, so this
 *  stands in for headshots everywhere. */
export default function Avatar({
  name,
  role,
  size = 32,
  className,
}: {
  name: string
  role?: string
  size?: number
  className?: string
}) {
  const g = role ? roleGroup(role) : 'bat'
  return (
    <span
      aria-hidden
      style={{ width: size, height: size, fontSize: Math.max(10, size * 0.36) }}
      className={clsx(
        'inline-flex shrink-0 items-center justify-center rounded-full border bg-card font-display font-medium leading-none',
        role ? ring[g] : 'border-rule text-ink-2',
        className,
      )}
    >
      {initials(name)}
    </span>
  )
}
