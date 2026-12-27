import type { ConfidentPick } from './api'

export interface Verdict {
  kind: 'pick' | 'close' | 'none'
  headline: string
  detail: string
  winner?: string
}

const whole = (p: number) => `${Math.round(p * 100)}%`

/**
 * The model's call for one match. It names a winner only when its larger
 * win probability reaches the cut-off chosen on 2023-25 validation data;
 * otherwise the match is too close to call. Formats without a cut-off
 * (too few recent matches to show the calls reach 80%) get probabilities only.
 */
export function modelVerdict(
  cp: ConfidentPick | null | undefined,
  team1Prob: number,
  label1: string,
  label2: string,
): Verdict {
  if (!cp || cp.cutoff == null) {
    return {
      kind: 'none',
      headline: 'No firm call for this format',
      detail: 'There are too few recent matches to show that its confident calls reach 80% accuracy, so it gives probabilities only.',
    }
  }
  const record =
    cp.holdout_accuracy != null && cp.holdout_coverage != null
      ? ` On unseen 2026 matches its firm calls were right ${whole(cp.holdout_accuracy)} of the time, and ${whole(cp.holdout_coverage)} of matches got one.`
      : ''
  const rule = `It names a winner only when it is at least ${whole(cp.cutoff)} sure.`
  if (cp.pick) {
    const winner = cp.pick === 'team1' ? label1 : label2
    return { kind: 'pick', winner, headline: `${winner} to win`, detail: `${rule}${record}` }
  }
  const fav = Math.max(team1Prob, 1 - team1Prob)
  return {
    kind: 'close',
    headline: 'Too close to call',
    detail: `${rule} Here the favourite is at ${whole(fav)}.${record}`,
  }
}
