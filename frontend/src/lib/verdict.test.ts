import { describe, expect, it } from 'vitest'
import { modelVerdict } from './verdict'

const cp = { cutoff: 0.78, pick: null, holdout_accuracy: 0.8554, holdout_coverage: 0.2387 }

describe('modelVerdict', () => {
  it('names team1 when the model picks it', () => {
    const v = modelVerdict({ ...cp, pick: 'team1' }, 0.83, 'India', 'Australia')
    expect(v.kind).toBe('pick')
    expect(v.headline).toBe('India to win')
    expect(v.detail).toContain('at least 78% sure')
    expect(v.detail).toContain('right 86% of the time')
    expect(v.detail).toContain('24% of matches')
  })
  it('names team2 when the model picks it', () => {
    expect(modelVerdict({ ...cp, pick: 'team2' }, 0.1, 'India', 'Australia').headline).toBe('Australia to win')
  })
  it('says too close to call below the cut-off, with the favourite', () => {
    const v = modelVerdict(cp, 0.35, 'India', 'Australia')
    expect(v.kind).toBe('close')
    expect(v.headline).toBe('Too close to call')
    expect(v.detail).toContain('favourite is at 65%')
  })
  it('makes no call when the format has no cut-off', () => {
    expect(modelVerdict({ ...cp, cutoff: null }, 0.9, 'A', 'B').kind).toBe('none')
    expect(modelVerdict(null, 0.9, 'A', 'B').kind).toBe('none')
  })
  it('leaves out the record when holdout numbers are missing', () => {
    const v = modelVerdict({ cutoff: 0.7, pick: 'team1', holdout_accuracy: null, holdout_coverage: null }, 0.8, 'A', 'B')
    expect(v.detail).not.toContain('2026')
  })
})
