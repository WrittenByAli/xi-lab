import { forwardRef } from 'react'
import clsx from 'clsx'

type Variant = 'primary' | 'accent' | 'secondary' | 'ghost'

const variants: Record<Variant, string> = {
  primary: 'bg-ink text-paper hover:bg-ink-2 hover:-translate-y-px hover:shadow-[0_8px_20px_-10px_rgba(0,0,0,0.5)]',
  accent:
    'bg-oxblood text-paper hover:bg-oxblood-2 hover:-translate-y-px shadow-[0_1px_0_rgba(255,255,255,0.15)_inset] hover:shadow-[0_10px_24px_-10px_var(--color-oxblood),0_1px_0_rgba(255,255,255,0.15)_inset]',
  secondary: 'bg-card text-ink border border-rule hover:border-ink-3 hover:bg-paper-2/60',
  ghost: 'text-ink-2 hover:text-ink hover:bg-paper-2',
}

interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant
  size?: 'sm' | 'md' | 'lg'
}

// eslint-disable-next-line react-refresh/only-export-components
export function buttonClasses(variant: Variant = 'primary', size: 'sm' | 'md' | 'lg' = 'md', className?: string) {
  return clsx(
    'inline-flex items-center justify-center gap-2 rounded-[3px] font-medium transition-[background-color,border-color,box-shadow,transform,color] duration-200 ease-[cubic-bezier(0.22,1,0.36,1)] active:translate-y-0 active:scale-[0.98] cursor-pointer select-none',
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
