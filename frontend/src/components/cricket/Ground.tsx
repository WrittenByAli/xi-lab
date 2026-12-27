import { useId } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import clsx from 'clsx'
import { initials, roleGroup, surname } from '../../lib/players'
import { EASE } from '../ui/motion'

/**
 * Original top-down illustration of a cricket ground: mown turf, boundary
 * rope, the 30-yard circle and the square with its pitch. Drawn in SVG so
 * it scales cleanly and needs no licensed photography.
 */
export function GroundArt({
  className,
  stripes = 14,
  detail = true,
}: {
  className?: string
  stripes?: number
  detail?: boolean
}) {
  const id = useId().replace(/:/g, '')
  const W = 600
  const H = 640
  const cx = W / 2
  const cy = H / 2
  const rx = 286
  const ry = 306
  const band = (2 * ry) / stripes
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className={className} role="img" aria-label="Top-down view of a cricket ground">
      <defs>
        <clipPath id={`clip-${id}`}>
          <ellipse cx={cx} cy={cy} rx={rx} ry={ry} />
        </clipPath>
        <radialGradient id={`vig-${id}`} cx="50%" cy="50%" r="55%">
          <stop offset="70%" stopColor="#171713" stopOpacity="0" />
          <stop offset="100%" stopColor="#171713" stopOpacity="0.07" />
        </radialGradient>
      </defs>
      <ellipse cx={cx} cy={cy} rx={rx + 10} ry={ry + 10} fill="none" stroke="var(--color-rule)" strokeWidth="1" />
      <g clipPath={`url(#clip-${id})`}>
        <rect x="0" y="0" width={W} height={H} fill="var(--color-turf)" />
        {Array.from({ length: stripes }).map((_, i) =>
          i % 2 === 0 ? null : (
            <rect key={i} x="0" y={cy - ry + i * band} width={W} height={band} fill="var(--color-turf-2)" />
          ),
        )}
        <rect x="0" y="0" width={W} height={H} fill={`url(#vig-${id})`} />
      </g>
      {/* Boundary rope */}
      <ellipse cx={cx} cy={cy} rx={rx - 6} ry={ry - 6} fill="none" stroke="var(--color-line)" strokeWidth="3" opacity="0.9" />
      {/* 30-yard circle */}
      <ellipse
        cx={cx}
        cy={cy}
        rx={rx * 0.56}
        ry={ry * 0.5}
        fill="none"
        stroke="var(--color-line)"
        strokeWidth="1.6"
        strokeDasharray="2 7"
        strokeLinecap="round"
        opacity="0.95"
      />
      {/* Square and pitch */}
      <rect x={cx - 46} y={cy - 92} width="92" height="184" fill="var(--color-strip)" opacity="0.35" />
      <rect x={cx - 13} y={cy - 74} width="26" height="148" rx="1" fill="var(--color-strip)" />
      {detail && (
        <g stroke="var(--color-line)" strokeWidth="1.4">
          <line x1={cx - 20} x2={cx + 20} y1={cy - 62} y2={cy - 62} />
          <line x1={cx - 20} x2={cx + 20} y1={cy + 62} y2={cy + 62} />
          <line x1={cx - 13} x2={cx + 13} y1={cy - 70} y2={cy - 70} />
          <line x1={cx - 13} x2={cx + 13} y1={cy + 70} y2={cy + 70} />
        </g>
      )}
      {detail && (
        <g fill="var(--color-ink-2)">
          {[-4, 0, 4].map((d) => (
            <rect key={`t${d}`} x={cx + d - 0.8} y={cy - 72} width="1.6" height="4" />
          ))}
          {[-4, 0, 4].map((d) => (
            <rect key={`b${d}`} x={cx + d - 0.8} y={cy + 68} width="1.6" height="4" />
          ))}
        </g>
      )}
    </svg>
  )
}

/** Field slots in % of the ground box. Slot 0 is behind the stumps and is
 *  used for the keeper when there is one; the rest is a standard ring. */
export const SLOTS: { x: number; y: number; name: string }[] = [
  { x: 50, y: 28.5, name: 'Keeper' },
  { x: 50, y: 72, name: 'Bowler' },
  { x: 65, y: 31, name: 'Slip' },
  { x: 83, y: 44, name: 'Point' },
  { x: 79, y: 64, name: 'Cover' },
  { x: 62, y: 84, name: 'Mid-off' },
  { x: 38, y: 84, name: 'Mid-on' },
  { x: 21, y: 64, name: 'Midwicket' },
  { x: 17, y: 44, name: 'Square leg' },
  { x: 30, y: 14, name: 'Fine leg' },
  { x: 70, y: 14, name: 'Third man' },
]

export interface GroundPlayer {
  player_id: string
  name: string
  role: string
  is_keeper: boolean
  bat_rating?: number
  bowl_rating?: number
}

/** Bowling rating for specialist bowlers, batting rating for everyone else. */
function headline(p: GroundPlayer): { k: string; v: number } | null {
  if (p.bat_rating === 0.5 && p.bowl_rating === -50) return null
  const g = p.is_keeper ? 'keeper' : roleGroup(p.role)
  if (g === 'bowl' && p.bowl_rating != null) return { k: 'BWL', v: p.bowl_rating }
  if (p.bat_rating != null) return { k: 'BAT', v: p.bat_rating }
  return null
}

const tokenRing: Record<string, string> = {
  bat: 'border-role-bat text-role-bat',
  bowl: 'border-role-bowl text-role-bowl',
  allround: 'border-role-allround text-role-allround',
  keeper: 'border-role-keeper text-role-keeper',
}

/** Puts the keeper behind the stumps and everyone else round the ring,
 *  keeping their order. Returns slot index per player id. */
export function assignSlots(players: GroundPlayer[]): Map<string, number> {
  const out = new Map<string, number>()
  const keeper = players.find((p) => p.is_keeper)
  if (keeper) out.set(keeper.player_id, 0)
  // Slot 0 stays free for a keeper added later, unless an XI without a keeper
  // needs it: eleven non-keepers would otherwise run past the last slot.
  let next = 1
  for (const p of players) {
    if (keeper && p.player_id === keeper.player_id) continue
    if (next < SLOTS.length) out.set(p.player_id, next++)
    else if (!keeper && ![...out.values()].includes(0)) out.set(p.player_id, 0)
  }
  return out
}

/** Monogram used both on the bench and on the ground. Sharing the
 *  layoutId is what makes a player travel between the two. */
export function PlayerToken({
  player,
  size = 40,
  className,
}: {
  player: GroundPlayer
  size?: number
  className?: string
}) {
  const g = player.is_keeper ? 'keeper' : roleGroup(player.role)
  return (
    <motion.span
      layoutId={`token-${player.player_id}`}
      transition={{ type: 'spring', stiffness: 340, damping: 30 }}
      style={{ width: size, height: size, fontSize: Math.max(10, size * 0.34) }}
      className={clsx(
        'inline-flex shrink-0 items-center justify-center rounded-full border-[1.5px] bg-card font-display font-medium leading-none shadow-[0_2px_0_rgba(23,23,19,0.08)]',
        tokenRing[g],
        className,
      )}
    >
      {initials(player.name)}
    </motion.span>
  )
}

export default function GroundXI({
  players,
  battingPosition,
  onRemove,
  className,
}: {
  players: GroundPlayer[]
  /** 1-based batting position by player id, when known. */
  battingPosition?: Map<string, number>
  onRemove?: (id: string) => void
  className?: string
}) {
  const slots = assignSlots(players)
  const filled = new Set(slots.values())
  return (
    <div className={clsx('mx-auto w-full max-w-[620px]', className)}>
    <div className="relative aspect-[600/640] w-full">
      <GroundArt className="absolute inset-0 h-full w-full" />
      {/* Empty slots */}
      {SLOTS.map((s, i) =>
        filled.has(i) ? null : (
          <span
            key={`empty-${i}`}
            aria-hidden
            className="absolute -translate-x-1/2 -translate-y-1/2 rounded-full border border-dashed border-line"
            style={{ left: `${s.x}%`, top: `${s.y}%`, width: 'clamp(28px,7.5%,44px)', aspectRatio: '1' }}
          />
        ),
      )}
      <ul aria-label="Players on the ground" className="absolute inset-0">
        <AnimatePresence>
          {players.map((p) => {
            const slot = SLOTS[slots.get(p.player_id) ?? 0] ?? SLOTS[0]
            const pos = battingPosition?.get(p.player_id)
            return (
              <motion.li
                key={p.player_id}
                initial={{ opacity: 0 }}
                animate={{ opacity: 1, left: `${slot.x}%`, top: `${slot.y}%` }}
                exit={{ opacity: 0, transition: { duration: 0.15 } }}
                transition={{ duration: 0.5, ease: EASE }}
                className="absolute -translate-x-1/2 -translate-y-1/2"
                style={{ left: `${slot.x}%`, top: `${slot.y}%` }}
              >
                <button
                  type="button"
                  onClick={() => onRemove?.(p.player_id)}
                  disabled={!onRemove}
                  title={onRemove ? `Send ${p.name} back to the squad` : p.name}
                  className="group flex flex-col items-center gap-1 cursor-pointer disabled:cursor-default"
                >
                  <span className="relative">
                    <PlayerToken
                      player={p}
                      className="h-[clamp(30px,7.2vw,44px)]! w-[clamp(30px,7.2vw,44px)]! transition-transform group-hover:-translate-y-0.5"
                    />
                    {pos != null && (
                      <span className="stat absolute -right-1.5 -top-1.5 flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-ink px-1 text-[10px] font-medium text-paper">
                        {pos}
                      </span>
                    )}
                  </span>
                  <span className="flex max-w-[96px] items-center overflow-hidden rounded-[2px] border border-rule bg-card/95 text-[10px] leading-none shadow-sm sm:max-w-[120px] sm:text-[11px]">
                    <span className="truncate px-1.5 py-[3px] font-medium text-ink">{surname(p.name)}</span>
                    {(() => {
                      const h = headline(p)
                      return h ? (
                        <span className="stat hidden shrink-0 border-l border-rule bg-paper-2 px-1 py-[3px] text-[9.5px] text-ink-2 sm:inline" title={h.k === 'BAT' ? 'Batting rating' : 'Bowling rating'}>
                          {h.v.toFixed(0)}
                        </span>
                      ) : null
                    })()}
                  </span>
                  {onRemove && <span className="sr-only">, send {p.name} back to the squad</span>}
                </button>
              </motion.li>
            )
          })}
        </AnimatePresence>
      </ul>
    </div>
      <div className="mt-2 text-center stat text-[11px] text-ink-3">{players.length}/11 on the field</div>
    </div>
  )
}
