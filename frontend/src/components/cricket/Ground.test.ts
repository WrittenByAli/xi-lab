import { describe, expect, it } from 'vitest'
import { SLOTS, assignSlots } from './Ground'

const player = (id: string, is_keeper = false) => ({ player_id: id, name: id, role: is_keeper ? 'keeper_bat' : 'pure_bat', is_keeper, bat_rating: 50, bowl_rating: -20 })

describe('assignSlots', () => {
  it('puts the keeper behind the stumps and everyone else round the ring in order', () => {
    const xi = [player('a'), player('k', true), player('b')]
    const s = assignSlots(xi)
    expect(s.get('k')).toBe(0)
    expect(s.get('a')).toBe(1)
    expect(s.get('b')).toBe(2)
  })

  it('keeps slot 0 free for a keeper while there is room', () => {
    const s = assignSlots(Array.from({ length: 10 }, (_, i) => player(`p${i}`)))
    expect([...s.values()]).not.toContain(0)
  })

  // Regression: eleven non-keepers used to be given slot 11, which does not
  // exist, and the whole app crashed with "reading 'x'".
  it('gives every one of eleven non-keepers a real, distinct slot', () => {
    const s = assignSlots(Array.from({ length: 11 }, (_, i) => player(`p${i}`)))
    const slots = [...s.values()]
    expect(slots).toHaveLength(11)
    expect(new Set(slots).size).toBe(11)
    for (const i of slots) expect(SLOTS[i]).toBeDefined()
  })

  it('handles a full XI with a keeper and an XI with two keepers', () => {
    const one = assignSlots([player('k', true), ...Array.from({ length: 10 }, (_, i) => player(`p${i}`))])
    expect(new Set(one.values()).size).toBe(11)
    const two = assignSlots([player('k1', true), player('k2', true), ...Array.from({ length: 9 }, (_, i) => player(`p${i}`))])
    expect(two.get('k1')).toBe(0)
    expect(new Set(two.values()).size).toBe(11)
    for (const i of two.values()) expect(SLOTS[i]).toBeDefined()
  })
})
