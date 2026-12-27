import clsx from 'clsx'
import { roleGroup, roleLabel as roleLabelFull } from '../../lib/players'

type Variant = 'default' | 'bat' | 'bowl' | 'allround' | 'keeper' | 'accent' | 'success' | 'danger' | 'caution'

const styles: Record<Variant, string> = {
  default: 'border-rule text-ink-2',
  bat: 'border-role-bat/30 text-role-bat',
  bowl: 'border-role-bowl/30 text-role-bowl',
  allround: 'border-role-allround/35 text-role-allround',
  keeper: 'border-role-keeper/30 text-role-keeper',
  accent: 'border-oxblood/30 text-oxblood',
  success: 'border-pitch/30 text-pitch',
  danger: 'border-oxblood/30 text-oxblood',
  caution: 'border-caution/30 text-caution',
}

interface BadgeProps {
  children: React.ReactNode
  variant?: Variant
  className?: string
}

export default function Badge({ children, variant = 'default', className }: BadgeProps) {
  return (
    <span
      className={clsx(
        'inline-flex items-center px-1.5 py-[3px] rounded-[2px] border text-[10px] font-semibold uppercase tracking-[0.08em] leading-none whitespace-nowrap',
        styles[variant],
        className,
      )}
    >
      {children}
    </span>
  )
}

export function roleBadgeVariant(role: string): Variant {
  return roleGroup(role)
}

export function roleLabel(role: string): string {
  return roleLabelFull(role)
}
