import { forwardRef } from 'react'
import clsx from 'clsx'
import { Search } from 'lucide-react'

interface InputProps extends React.InputHTMLAttributes<HTMLInputElement> {
  icon?: boolean
}

const Input = forwardRef<HTMLInputElement, InputProps>(({ className, icon, ...props }, ref) => {
  if (icon) {
    return (
      <div className="relative">
        <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-[15px] h-[15px] text-ink-4 pointer-events-none" />
        <input ref={ref} className={clsx('field pl-9', className)} {...props} />
      </div>
    )
  }
  return <input ref={ref} className={clsx('field', className)} {...props} />
})

Input.displayName = 'Input'
export default Input
