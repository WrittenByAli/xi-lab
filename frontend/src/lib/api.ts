const BASE = '/api'

/** Months of matches a squad comes from. The Selection Room counts the same (agentic/xi-api.js),
 *  so a match gets one forecast on the whole site. */
export const SQUAD_MONTHS = 18

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  })
  if (!res.ok) {
    const body = await res.text()
    throw new Error(`${res.status}: ${body}`)
  }
  return res.json()
}

export type Gender = 'male' | 'female'
export type PitchCondition =
  | 'auto'
  | 'balanced'
  | 'batting_friendly'
  | 'bowling_friendly'
  | 'spin_friendly'
  | 'seam_friendly'
export type TossDecision = 'bat' | 'bowl'

export interface PlayerIn {
  player_id: string
  name: string
  role: string
  bat_rating: number
  bowl_rating: number
  is_keeper: boolean
  is_overseas: boolean
  bat_hand: string
  bowl_type: string
}

export interface PlayerSummary {
  player_id: string
  name: string
  role: string
  bat_rating: number
  bowl_rating: number
  is_keeper: boolean
  is_overseas: boolean
}

export interface RecommendResponse {
  xi: PlayerSummary[]
  win_prob: number
  /** 'rating_score' when no opponent was given: a normalised rating, not a probability. */
  win_prob_kind?: 'rating_score' | 'simulated'
  batting_order: string[]
  bowling_plan: Record<string, number>
  tie_set: string[][]
  swap_matrix: Record<string, Record<string, number>>
  warnings: string[]
}

export interface ScoreDistribution {
  mean: number
  std: number
  median: number
  q10: number
  q90: number
}

/** Calibrated match-outcome model (ml/models/match). Sums to 1; no tie. */
export interface ConfidentPick {
  /** Larger win probability needed before the model names a winner. */
  cutoff: number | null
  pick: 'team1' | 'team2' | null
  holdout_accuracy: number | null
  holdout_coverage: number | null
}

export interface ConfidentPicksSummary {
  cutoff: number | null
  rule?: string
  validation?: { pooled?: { n: number; coverage: number; accuracy: number; accuracy_ci95: [number, number] } }
  holdout_2026?: {
    n: number
    coverage: number
    accuracy: number
    accuracy_ci95: [number, number]
    all_matches_accuracy: number
    n_holdout: number
  }
}

export interface MatchModelPrediction {
  team1_win_prob: number
  team2_win_prob: number
  moment: 'pre_toss' | 'post_toss'
  model_version: string
  data_through: string | null
  n_unknown_players: number
  warnings: string[]
  confident_pick?: ConfidentPick | null
}

export interface SimulateResponse {
  team1_win_prob: number
  team2_win_prob: number
  tie_prob: number
  team1_scores: ScoreDistribution
  team2_scores: ScoreDistribution
  batting_first?: 'team1' | 'team2' | 'both'
  warnings?: string[]
  /** Headline probability when a calibrated model exists for this format. */
  model?: MatchModelPrediction | null
}

export interface PhaseRating {
  phase: string
  bat_sr: number | null
  bowl_econ: number | null
  balls: number
}

export interface PlayerProfile {
  player_id: string
  name: string
  role: string
  bat_hand: string | null
  bowl_type: string | null
  is_keeper: boolean
  bat_rating: number | null
  bowl_rating: number | null
  bat_sr: number | null
  bat_avg: number | null
  bowl_econ: number | null
  bowl_sr: number | null
  phase_ratings: PhaseRating[]
  total_balls_bat: number
  total_balls_bowl: number
}

export interface PlayerSearchResult {
  player_id: string
  name: string
  bat_hand: string | null
  bowl_type: string | null
  is_keeper: boolean
}

export interface BacktestMetrics {
  format: string
  test_matches: number
  brier_score: number | null
  log_loss: number | null
  accuracy: number | null
  kelly_roi: number | null
  calibration: { bin_center: number; predicted_mean: number; actual_mean: number; count: number }[]
  test_period?: string | null
  model_version?: string | null
  serving_version?: string | null
  serving_trained_through?: string | null
  model_type?: string | null
  accuracy_ci95?: [number, number] | null
  brier_ci95?: [number, number] | null
  log_loss_ci95?: [number, number] | null
  balanced_accuracy?: number | null
  macro_f1?: number | null
  ece?: number | null
  confidence_table?: { min_confidence: number; coverage: number; n: number; accuracy: number }[] | null
  subsets?: Record<string, { n: number; accuracy: number; accuracy_ci95?: [number, number] }> | null
  confident_picks?: ConfidentPicksSummary | null
}

export interface TeamSummary {
  team: string
  recent_matches: number
  squad_size: number
}

export interface SquadPlayer {
  player_id: string
  name: string
  role: string
  bat_rating: number
  bowl_rating: number
  bat_hand: string
  bowl_type: string
  is_keeper: boolean
  recent_matches: number
}

export interface TeamSquad {
  team: string
  format: string
  gender: Gender
  all_time: boolean
  squad_size: number
  players: SquadPlayer[]
}

export interface Venue {
  venue_id: string
  name: string
  match_count: number
}

export interface CompareResponse {
  delta_wp: number
  ci_lower: number
  ci_upper: number
  team_a_wp: number
  team_b_wp: number
  warnings?: string[]
  model_team_a?: MatchModelPrediction | null
  model_team_b?: MatchModelPrediction | null
  model_delta_wp?: number | null
}

export interface PredictionRecord {
  match_id: string
  date: string
  team1: string
  team2: string
  predicted_wp: number
  actual_winner: string | null
  correct: boolean | null
}

export interface LiveStats {
  total: number
  resolved?: number
  correct: number
  accuracy: number | null
}

export interface MatchContext {
  venue?: string | null
  pitchCondition?: PitchCondition
  tossDecision?: TossDecision | null
  /** Team names feed the calibrated model's team-level features (team Elo, head-to-head). */
  team1Name?: string | null
  team2Name?: string | null
}

export const api = {
  health: () => request<{ status: string; version: string }>('/health'),

  recommend: (
    squad: PlayerIn[],
    format = 't20',
    gender: Gender = 'male',
    opponentTeam?: string | null,
    ctx: MatchContext = {},
    maxOverseas = 4
  ) =>
    request<RecommendResponse>('/recommend', {
      method: 'POST',
      body: JSON.stringify({
        squad,
        format,
        gender,
        opponent_team: opponentTeam || null,
        opponent_months: SQUAD_MONTHS,
        venue: ctx.venue || null,
        pitch_condition: ctx.pitchCondition ?? 'auto',
        toss_decision: ctx.tossDecision ?? null,
        max_overseas: maxOverseas,
      }),
    }),

  simulate: (
    team1: PlayerIn[],
    team2: PlayerIn[],
    format = 't20',
    gender: Gender = 'male',
    ctx: MatchContext = {},
    nSims = 5000
  ) =>
    request<SimulateResponse>('/simulate', {
      method: 'POST',
      body: JSON.stringify({
        team1,
        team2,
        format,
        gender,
        venue: ctx.venue || null,
        pitch_condition: ctx.pitchCondition ?? 'auto',
        toss_decision: ctx.tossDecision ?? null,
        n_sims: nSims,
        team1_name: ctx.team1Name || null,
        team2_name: ctx.team2Name || null,
      }),
    }),

  searchPlayers: (q: string, limit = 20) =>
    request<PlayerSearchResult[]>(`/player/search?q=${encodeURIComponent(q)}&limit=${limit}`),

  getPlayer: (id: string, format = 't20', gender: Gender = 'male') =>
    request<PlayerProfile>(
      `/player/${encodeURIComponent(id)}?format=${format}&gender=${gender}`
    ),

  getResults: (format = 't20', gender: Gender = 'male') =>
    request<BacktestMetrics>(`/results?format=${format}&gender=${gender}`),

  getAllMetrics: (format = 't20', gender: Gender = 'male') =>
    request<Record<string, unknown>>(`/results/all?format=${format}&gender=${gender}`),

  listTeams: (format = 't20', gender: Gender = 'male', limit = 50) =>
    request<TeamSummary[]>(`/teams?format=${format}&gender=${gender}&limit=${limit}`),

  getSquad: (team: string, format = 't20', gender: Gender = 'male', allTime = false, months = SQUAD_MONTHS) =>
    request<TeamSquad>(
      `/teams/${encodeURIComponent(team)}/squad?format=${format}&gender=${gender}` +
        (allTime ? '&all_time=true' : `&months=${months}`)
    ),

  getLive: (format = 't20', limit = 50) =>
    request<PredictionRecord[]>(`/live?format=${format}&limit=${limit}`),

  getLiveStats: (format = 't20') => request<LiveStats>(`/live/stats?format=${format}`),

  getVenues: (format = 't20', gender: Gender = 'male') =>
    request<Venue[]>(`/teams/venues?format=${format}&gender=${gender}`),

  compare: (
    teamA: PlayerIn[],
    teamB: PlayerIn[],
    opponent: PlayerIn[],
    format = 't20',
    gender: Gender = 'male',
    ctx: MatchContext = {},
    nSims = 10000
  ) =>
    request<CompareResponse>('/compare', {
      method: 'POST',
      body: JSON.stringify({
        team1_a: teamA,
        team1_b: teamB,
        opponent,
        format,
        gender,
        venue: ctx.venue || null,
        pitch_condition: ctx.pitchCondition ?? 'auto',
        n_sims: nSims,
        team1_name: ctx.team1Name || null,
        opponent_name: ctx.team2Name || null,
      }),
    }),
}
