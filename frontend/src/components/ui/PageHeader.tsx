import { AnimatedHeading } from './motion'
import { motion } from 'framer-motion'

interface PageHeaderProps {
  index?: string
  kicker?: string
  title: string
  description?: React.ReactNode
  children?: React.ReactNode
}

/** Editorial page header: numbered kicker, serif title, standfirst, actions. */
export default function PageHeader({ index, kicker, title, description, children }: PageHeaderProps) {
  return (
    <header className="pt-8 sm:pt-12 pb-6 sm:pb-8">
      <div className="flex flex-col gap-6 lg:flex-row lg:items-end lg:justify-between">
        <div className="max-w-3xl">
          {(index || kicker) && (
            <motion.div
              className="eyebrow mb-3 flex items-center gap-3"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              transition={{ duration: 0.5 }}
            >
              {index && <span className="text-oxblood">{index}</span>}
              {index && kicker && <span className="h-px w-6 bg-rule-strong" />}
              {kicker && <span>{kicker}</span>}
            </motion.div>
          )}
          <AnimatedHeading
            text={title}
            className="font-display text-[38px] sm:text-[52px] leading-[1.02] text-ink"
          />
          {description && (
            <motion.p
              className="mt-4 text-[15px] leading-relaxed text-ink-2 max-w-2xl"
              initial={{ opacity: 0, y: 6 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.6, delay: 0.25 }}
            >
              {description}
            </motion.p>
          )}
        </div>
        {children && (
          <motion.div
            className="flex flex-wrap items-center gap-2"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ duration: 0.5, delay: 0.3 }}
          >
            {children}
          </motion.div>
        )}
      </div>
    </header>
  )
}
