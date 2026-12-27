import clsx from 'clsx'

export default function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden className={clsx('animate-pulse rounded-[3px] bg-paper-3/70', className)} />
}
