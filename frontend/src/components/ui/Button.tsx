import { forwardRef } from 'react'
import clsx from 'clsx'

type Variant = 'primary' | 'accent' | 'secondary' | 'ghost'

const variants: Record<Variant, string> = {
  primary: 'bg-ink text-paper hover:bg-ink-2 active:translate-y-px',
  accent: 'bg-oxblood text-paper hover:bg-oxblood-2 active:translate-y-px',
  secondary: 'bg-card text-ink border border-rule hover:border-ink-3 active:translate-y-px',
  ghost: 'text-ink-2 hover:text-ink hover:bg-paper-2',
}

interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant
  size?: 'sm' | 'md' | 'lg'
}

// eslint-disable-next-line react-refresh/only-export-components
export function buttonClasses(variant: Variant = 'primary', size: 'sm' | 'md' | 'lg' = 'md', className?: string) {
  return clsx(
    'inline-flex items-center justify-center gap-2 rounded-[3px] font-medium transition-colors duration-150 cursor-pointer select-none',
    'disabled:opacity-40 disabled:pointer-events-none',
    variants[variant],
    size === 'sm' && 'px-3 py-1.5 text-[12px]',
    size === 'md' && 'px-4 py-2.5 text-[13px]',
    size === 'lg' && 'px-5 py-3 text-[14px]',
    className,
  )
}

const Button = forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant = 'primary', size = 'md', children, type = 'button', ...props }, ref) => (
    <button ref={ref} type={type} className={buttonClasses(variant, size, className)} {...props}>
      {children}
    </button>
  ),
)

Button.displayName = 'Button'
export default Button
