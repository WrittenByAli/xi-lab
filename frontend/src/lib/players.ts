import { api } from './api'
import type { Gender, PlayerIn, PlayerProfile, PlayerSearchResult, PlayerSummary, SquadPlayer } from './api'

// Shared conversions between the API's player shapes. These used to be
// copied into each page; keeping one copy means every page sends the
// optimiser exactly the same player data.

// Fallback only: /player/search returns bio fields, not rating or role, so
// this placeholder is replaced by the real profile once it loads. It is kept
// as-is only if that fetch fails (a debutant with no rating snapshot yet).
export function makePlayerIn(p: PlayerSearchResult): PlayerIn {
  return {
    player_id: p.player_id,
    name: p.name,
    role: 'pure_bat',
    bat_rating: 0.5,
    bowl_rating: -50.0,
    is_keeper: p.is_keeper,
    is_overseas: false,
    bat_hand: p.bat_hand ?? 'R',
    bowl_type: p.bowl_type ?? 'none',
  }
}

export function profileToPlayerIn(p: PlayerSearchResult, profile: PlayerProfile): PlayerIn {
  return {
    player_id: p.player_id,
    name: p.name,
    role: profile.role,
    bat_rating: profile.bat_rating ?? 0.5,
    bowl_rating: profile.bowl_rating ?? -50.0,
    is_keeper: p.is_keeper,
    is_overseas: false,
    bat_hand: p.bat_hand ?? 'R',
    bowl_type: p.bowl_type ?? 'none',
  }
}

export function squadPlayerToPlayerIn(p: SquadPlayer): PlayerIn {
  return {
    player_id: p.player_id,
    name: p.name,
    role: p.role,
    bat_rating: p.bat_rating,
    bowl_rating: p.bowl_rating,
    is_keeper: p.is_keeper,
    is_overseas: false,
    bat_hand: p.bat_hand ?? 'R',
    bowl_type: p.bowl_type ?? 'none',
  }
}

/** Placeholder first so the UI responds at once, then the real rating and
 *  role replace it when /player/{id} resolves. Without this every searched
 *  player would carry the same neutral rating into the optimiser. */
export function addPlayerWithProfile(
  p: PlayerSearchResult,
  format: string,
  gender: Gender,
  setTeam: (fn: (prev: PlayerIn[]) => PlayerIn[]) => void,
) {
  setTeam((prev) => (prev.some((s) => s.player_id === p.player_id) ? prev : [...prev, makePlayerIn(p)]))
  api
    .getPlayer(p.player_id, format, gender)
    .then((profile) => {
      setTeam((prev) => prev.map((s) => (s.player_id === p.player_id ? profileToPlayerIn(p, profile) : s)))
    })
    .catch(() => {
      /* debutant with no rating yet: keep the neutral placeholder */
    })
}

export function initials(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .map((w) => w[0])
    .join('')
    .slice(0, 2)
    .toUpperCase()
}

export function surname(name: string): string {
  const parts = name.trim().split(/\s+/)
  return parts[parts.length - 1] ?? name
}

export type RoleGroup = 'bat' | 'bowl' | 'allround' | 'keeper'

export function roleGroup(role: string): RoleGroup {
  if (role.includes('keeper')) return 'keeper'
  if (role.includes('allrounder')) return 'allround'
  if (role.includes('bowl')) return 'bowl'
  return 'bat'
}

export const ROLE_GROUP_LABEL: Record<RoleGroup, string> = {
  bat: 'Batters',
  bowl: 'Bowlers',
  allround: 'All-rounders',
  keeper: 'Keepers',
}

export function roleLabel(role: string): string {
  const map: Record<string, string> = {
    pure_bat: 'Batter',
    pure_bowl: 'Bowler',
    bat_allrounder: 'Batting AR',
    bowl_allrounder: 'Bowling AR',
    keeper_bat: 'WK-Batter',
  }
  return map[role] || role.replace(/_/g, ' ')
}

const BOWL_TYPE_LABEL: Record<string, string> = {
  pace: 'Pace',
  off: 'Off-spin',
  leg: 'Leg-spin',
  left_orth: 'Left-arm orthodox',
  left_wrist: 'Left-arm wrist spin',
  none: 'Does not bowl',
}

export function bowlTypeLabel(t: string | null | undefined): string | null {
  if (!t || t === 'unknown') return null
  return BOWL_TYPE_LABEL[t] ?? t.replace(/_/g, ' ')
}

export function batHandLabel(h: string | null | undefined): string | null {
  if (h === 'R') return 'Right-hand bat'
  if (h === 'L') return 'Left-hand bat'
  return null
}

export function isSpin(t: string | null | undefined): boolean {
  return t === 'off' || t === 'leg' || t === 'left_orth' || t === 'left_wrist'
}

/** A bowling option: a known bowling type, or, where the type was not
 *  recorded, a bowling or all-rounder role. */
export function bowls(p: { bowl_type?: string | null; role: string }): boolean {
  if (p.bowl_type === 'none') return false
  if (p.bowl_type && p.bowl_type !== 'unknown') return true
  return p.role.includes('bowl') || p.role.includes('allrounder')
}

type AnyPlayer = Pick<PlayerSummary, 'role' | 'is_keeper'> & { bowl_type?: string | null }

/** Role counts for a set of players, keepers counted once. */
export function composition(players: AnyPlayer[]) {
  const c = { bat: 0, bowl: 0, allround: 0, keeper: 0, bowlingOptions: 0 }
  for (const p of players) {
    const g = p.is_keeper ? 'keeper' : roleGroup(p.role)
    c[g] += 1
    if (bowls({ role: p.role, bowl_type: p.bowl_type })) c.bowlingOptions += 1
  }
  return c
}

/** Plain checks on an XI's make-up. These are rules of thumb about the
 *  selection itself, not model output, and the UI labels them that way. */
export function compositionChecks(players: AnyPlayer[], format: string): string[] {
  if (players.length === 0) return []
  const notes: string[] = []
  const c = composition(players)
  if (players.length < 11) notes.push(`${11 - players.length} place${players.length === 10 ? '' : 's'} still open.`)
  if (!players.some((p) => p.is_keeper || p.role.includes('keeper'))) notes.push('No wicket-keeper selected.')
  const minBowlers = format === 'test' ? 4 : 5
  if (players.length >= 11 && c.bowlingOptions < minBowlers)
    notes.push(`Only ${c.bowlingOptions} bowling option${c.bowlingOptions === 1 ? '' : 's'}; ${minBowlers} is the usual minimum in ${format.toUpperCase()}.`)
  return notes
}

/** Overs a single bowler may bowl, per format. Test has no cap. */
export function maxOversPerBowler(format: string): number | null {
  if (format === 't20') return 4
  if (format === 'odi') return 10
  return null
}

/** The API fills players with no rating snapshot with these neutral
 *  placeholders (0.5 bat, -50 bowl). Show them as unrated, not as numbers. */
export function isUnrated(p: { bat_rating: number | null; bowl_rating: number | null }): boolean {
  return (p.bat_rating == null || p.bat_rating === 0.5) && (p.bowl_rating == null || p.bowl_rating === -50)
}
