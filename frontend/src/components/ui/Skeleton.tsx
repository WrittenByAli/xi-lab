import clsx from 'clsx'

export default function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden className={clsx('shimmer rounded-[3px]', className)} />
}
