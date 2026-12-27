import { forwardRef, useImperativeHandle, useRef } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import clsx from 'clsx'
import { Search, X } from 'lucide-react'

interface InputProps extends React.InputHTMLAttributes<HTMLInputElement> {
  /** Show a search icon. */
  icon?: boolean
  /** Show a clear button while there is text; called when pressed. */
  onClear?: () => void
  wrapperClassName?: string
}

/**
 * Text field with an accent underline that draws in from the centre on
 * focus, an icon that brightens with it, and an optional clear button.
 */
const Input = forwardRef<HTMLInputElement, InputProps>(({ className, wrapperClassName, icon, onClear, value, ...props }, ref) => {
  const inner = useRef<HTMLInputElement>(null)
  useImperativeHandle(ref, () => inner.current as HTMLInputElement)
  const hasText = value != null && String(value).length > 0
  return (
    <div className={clsx('field-wrap group', wrapperClassName)}>
      {icon && (
        <Search className="pointer-events-none absolute left-3 top-1/2 z-[1] h-[15px] w-[15px] -translate-y-1/2 text-ink-4 transition-colors duration-200 group-focus-within:text-ink" />
      )}
      <input ref={inner} value={value} className={clsx('field', icon && 'pl-9', onClear && 'pr-9', className)} {...props} />
      <AnimatePresence>
        {onClear && hasText && !props.disabled && (
          <motion.button
            type="button"
            initial={{ opacity: 0, scale: 0.6 }}
            animate={{ opacity: 1, scale: 1 }}
            exit={{ opacity: 0, scale: 0.6 }}
            transition={{ duration: 0.15 }}
            onClick={() => {
              onClear()
              inner.current?.focus()
            }}
            className="absolute right-2 top-1/2 z-[1] -translate-y-1/2 rounded-full p-1 text-ink-4 hover:bg-paper-3 hover:text-ink cursor-pointer"
            aria-label="Clear"
          >
            <X className="h-3 w-3" />
          </motion.button>
        )}
      </AnimatePresence>
    </div>
  )
})

Input.displayName = 'Input'
export default Input
