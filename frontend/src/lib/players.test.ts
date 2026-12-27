import { describe, expect, it } from 'vitest'
import {
  batHandLabel,
  bowlTypeLabel,
  bowls,
  composition,
  compositionChecks,
  initials,
  isSpin,
  isUnrated,
  makePlayerIn,
  maxOversPerBowler,
  profileToPlayerIn,
  roleGroup,
  roleLabel,
  squadPlayerToPlayerIn,
  surname,
} from './players'
import type { PlayerProfile, PlayerSearchResult, SquadPlayer } from './api'

const search: PlayerSearchResult = { player_id: 'p1', name: 'Jasprit Bumrah', bat_hand: 'R', bowl_type: 'pace', is_keeper: false }

const p = (role: string, opts: Partial<{ is_keeper: boolean; bowl_type: string | null }> = {}) => ({
  role,
  is_keeper: opts.is_keeper ?? false,
  bowl_type: opts.bowl_type === undefined ? 'unknown' : opts.bowl_type,
})

describe('player conversions', () => {
  it('makePlayerIn uses the neutral placeholder rating', () => {
    const x = makePlayerIn(search)
    expect(x).toMatchObject({ player_id: 'p1', role: 'pure_bat', bat_rating: 0.5, bowl_rating: -50, bowl_type: 'pace', is_overseas: false })
    expect(isUnrated(x)).toBe(true)
  })
  it('makePlayerIn fills missing hand and bowling type', () => {
    const x = makePlayerIn({ ...search, bat_hand: null, bowl_type: null })
    expect(x.bat_hand).toBe('R')
    expect(x.bowl_type).toBe('none')
  })
  it('profileToPlayerIn takes the role and ratings from the profile', () => {
    const profile = { role: 'pure_bowl', bat_rating: 40, bowl_rating: -12 } as PlayerProfile
    expect(profileToPlayerIn(search, profile)).toMatchObject({ role: 'pure_bowl', bat_rating: 40, bowl_rating: -12 })
    const noRatings = { role: 'pure_bowl', bat_rating: null, bowl_rating: null } as PlayerProfile
    expect(isUnrated(profileToPlayerIn(search, noRatings))).toBe(true)
  })
  it('squadPlayerToPlayerIn keeps the squad fields', () => {
    const sp: SquadPlayer = { player_id: 'k', name: 'A Keeper', role: 'keeper_bat', bat_rating: 90, bowl_rating: -20, bat_hand: 'L', bowl_type: 'none', is_keeper: true, recent_matches: 9 }
    expect(squadPlayerToPlayerIn(sp)).toEqual({ player_id: 'k', name: 'A Keeper', role: 'keeper_bat', bat_rating: 90, bowl_rating: -20, is_keeper: true, is_overseas: false, bat_hand: 'L', bowl_type: 'none' })
  })
})

describe('names', () => {
  it('initials', () => {
    expect(initials('Virat Kohli')).toBe('VK')
    expect(initials('  ms   dhoni ')).toBe('MD')
    expect(initials('Kagiso Rabada Junior')).toBe('KR')
    expect(initials('Shakib')).toBe('S')
  })
  it('surname', () => {
    expect(surname('Virat Kohli')).toBe('Kohli')
    expect(surname('Rashid')).toBe('Rashid')
    expect(surname('  AB de Villiers ')).toBe('Villiers')
  })
})

describe('roles', () => {
  it('roleGroup', () => {
    expect(roleGroup('keeper_bat')).toBe('keeper')
    expect(roleGroup('bat_allrounder')).toBe('allround')
    expect(roleGroup('bowl_allrounder')).toBe('allround')
    expect(roleGroup('pure_bowl')).toBe('bowl')
    expect(roleGroup('pure_bat')).toBe('bat')
    expect(roleGroup('something_else')).toBe('bat')
  })
  it('roleLabel', () => {
    expect(roleLabel('pure_bat')).toBe('Batter')
    expect(roleLabel('keeper_bat')).toBe('WK-Batter')
    expect(roleLabel('new_role_type')).toBe('new role type')
  })
  it('bowling labels', () => {
    expect(bowlTypeLabel('pace')).toBe('Pace')
    expect(bowlTypeLabel('left_wrist')).toBe('Left-arm wrist spin')
    expect(bowlTypeLabel('unknown')).toBeNull()
    expect(bowlTypeLabel(null)).toBeNull()
    expect(bowlTypeLabel('slow_medium')).toBe('slow medium')
    expect(batHandLabel('R')).toBe('Right-hand bat')
    expect(batHandLabel('L')).toBe('Left-hand bat')
    expect(batHandLabel('unknown')).toBeNull()
  })
  it('isSpin', () => {
    for (const t of ['off', 'leg', 'left_orth', 'left_wrist']) expect(isSpin(t)).toBe(true)
    for (const t of ['pace', 'none', 'unknown', null]) expect(isSpin(t)).toBe(false)
  })
  it('bowls', () => {
    expect(bowls({ role: 'pure_bowl', bowl_type: 'none' })).toBe(false)
    expect(bowls({ role: 'pure_bat', bowl_type: 'off' })).toBe(true)
    expect(bowls({ role: 'bowl_allrounder', bowl_type: 'unknown' })).toBe(true)
    expect(bowls({ role: 'bat_allrounder', bowl_type: null })).toBe(true)
    expect(bowls({ role: 'pure_bat', bowl_type: 'unknown' })).toBe(false)
  })
})

describe('composition', () => {
  it('counts keepers once and bowling options separately', () => {
    const c = composition([p('keeper_bat', { is_keeper: true, bowl_type: 'none' }), p('pure_bat', { bowl_type: 'none' }), p('pure_bowl', { bowl_type: 'pace' }), p('bat_allrounder', { bowl_type: 'off' })])
    expect(c).toEqual({ bat: 1, bowl: 1, allround: 1, keeper: 1, bowlingOptions: 2 })
  })
  it('a keeper flagged by is_keeper counts as keeper whatever the role', () => {
    expect(composition([p('pure_bat', { is_keeper: true })]).keeper).toBe(1)
  })
})

describe('compositionChecks', () => {
  const xi = (bowlers: number, keeper = true) => [
    ...(keeper ? [p('keeper_bat', { is_keeper: true, bowl_type: 'none' })] : [p('pure_bat', { bowl_type: 'none' })]),
    ...Array.from({ length: 10 - bowlers }, () => p('pure_bat', { bowl_type: 'none' })),
    ...Array.from({ length: bowlers }, () => p('pure_bowl', { bowl_type: 'pace' })),
  ]
  it('is silent for an empty selection', () => {
    expect(compositionChecks([], 't20')).toEqual([])
  })
  it('counts open places with the right plural', () => {
    expect(compositionChecks(xi(5).slice(0, 10), 't20')).toContain('1 place still open.')
    expect(compositionChecks(xi(5).slice(0, 8), 't20')).toContain('3 places still open.')
  })
  it('flags a missing keeper', () => {
    expect(compositionChecks(xi(5, false), 't20')).toContain('No wicket-keeper selected.')
    expect(compositionChecks(xi(5), 't20')).not.toContain('No wicket-keeper selected.')
  })
  it('needs five bowlers in white-ball cricket and four in Tests', () => {
    expect(compositionChecks(xi(5), 't20')).toEqual([])
    expect(compositionChecks(xi(4), 't20')).toEqual(['Only 4 bowling options; 5 is the usual minimum in T20.'])
    expect(compositionChecks(xi(4), 'test')).toEqual([])
    expect(compositionChecks(xi(1), 'odi')).toEqual(['Only 1 bowling option; 5 is the usual minimum in ODI.'])
  })
  it('does not complain about bowlers before the XI is complete', () => {
    expect(compositionChecks(xi(0).slice(0, 5), 't20').some((n) => n.includes('bowling option'))).toBe(false)
  })
})

describe('format rules', () => {
  it('maxOversPerBowler', () => {
    expect(maxOversPerBowler('t20')).toBe(4)
    expect(maxOversPerBowler('odi')).toBe(10)
    expect(maxOversPerBowler('test')).toBeNull()
  })
  it('isUnrated', () => {
    expect(isUnrated({ bat_rating: 0.5, bowl_rating: -50 })).toBe(true)
    expect(isUnrated({ bat_rating: null, bowl_rating: null })).toBe(true)
    expect(isUnrated({ bat_rating: 0.5, bowl_rating: -12 })).toBe(false)
    expect(isUnrated({ bat_rating: 80, bowl_rating: -50 })).toBe(false)
  })
})
