export function statusColor(status: string): string | undefined {
  if (status === 'succeeded' || status === 'complete' || status === 'confirmed' || status === 'ready') return 'success'
  if (status === 'failed' || status === 'cancelled' || status === 'blocked' || status === 'stale' || status === 'invalid')
    return 'error'
  if (['queued', 'running', 'cancel_requested', 'evaluating', 'partial', 'retry_wait'].includes(status)) return 'processing'
  return undefined
}

export type MapVersion = {
  id: string
  sha256: string
  config: {
    name: string
    quant_weight: string
    up_session: number
    down_session: number
    flat_session: number
    formula_version: string
    fusion_mode?: 'linear' | 'risk_gate'
    veto_ai_threshold?: number
    veto_penalty?: string
    confidence_gating?: boolean
  }
}

export type EvidenceBundle = {
  profile: string
  industry?: string | null
  name?: string | null
  tech_summary?: {
    bars_count?: number
    return_5d?: number | null
    return_20d?: number | null
    return_60d?: number | null
    ma5_vs_ma20?: number | null
    volatility_20d?: number | null
    max_drawdown_60d?: number | null
    price_pos_60d?: number | null
    volume_ratio_5d?: number | null
    rsi_14?: number | null
  }
  valuation?: {
    date?: string
    pe_ttm?: number | null
    pb_mrq?: number | null
    ps_ttm?: number | null
    pcf_ncf_ttm?: number | null
    is_st?: boolean
    suspended?: boolean
  } | null
  fundamentals?: {
    report_period?: string
    disclosed_at?: string
    roe?: number | null
    np_margin?: number | null
    gp_margin?: number | null
    net_profit_yoy?: number | null
    revenue_yoy?: number | null
    debt_to_assets?: number | null
    cfo_to_np?: number | null
  } | null
  anomaly_flags?: {
    level: 'high' | 'medium' | 'positive' | 'clean' | string
    risk_count: number
    flags: { code: string; severity: string; label: string }[]
  } | null
  recent_news?: { title: string; published_at: string; sentiment?: string | null }[]
}

export type JointModel = { id: string; name: string; max_output_tokens: number; enabled?: boolean }

export type Prediction = { id: string; as_of: string }

export type LakeResearchEvidence = {
  lake_research_task_id: string
  predictions_sha256: string
  oos_days: number | null
  oos_rank_ic_mean: number | null
  oos_rank_icir: number | null
  oos_ic_positive_ratio: number | null
  reconciliation_passed: boolean
  equity_max_rel_diff: number | null
  net_total_return: number | null
  benchmark_total_return: number | null
  excess_return: number | null
  top_features: { feature: string; gain: number }[]
}

export type LakeSource = {
  task_id: string
  created_at: string | null
  as_of: string
  start_date: string | null
  end_date: string | null
  universe_size: number | null
  available: boolean
  evidence: LakeResearchEvidence
}

export type ScreenSource = {
  task_id: string
  created_at: string | null
  as_of: string
  total: number
  total_scanned?: number | null
  matched_count?: number | null
  source?: string | null
  factor_weights: Record<string, number>
  available: boolean
}

export type JointCandidate = {
  assessment?: string
  instrument: string
  raw_score: number
  quant_rank: number
  quant_score: number
  quant_stance?: 'bullish' | 'bearish' | 'neutral'
  ai_stance?: 'bullish' | 'bearish' | 'neutral'
  ai_score?: number
  confidence?: 'low' | 'medium' | 'high'
  key_risks?: string[]
  score_source?: 'ai_score' | 'session_label_mapping'
  divergence?: 'aligned' | 'divergent' | 'partial'
  fusion_mode?: 'linear' | 'risk_gate'
  effective_ai_weight?: number
  pre_veto_score?: number
  risk_veto?: string
  selected: boolean
  ai_status: string
  reason: string | null
  label: string | null
  joint_score: number | null
  joint_rank: number | null
  child_task_id: string | null
  evidence_sha256: string
  citations: Record<string, unknown>[]
  evidence: {
    available_at: string
    bars: { date: string; open: number; close: number }[]
    evidence_bundle?: EvidenceBundle
  }
}

export type JointResult = {
  mode?: string
  source_kind?: 'lake_research' | 'prediction' | 'screen_cross_section'
  parent_task_id: string
  as_of: string
  mapping: MapVersion
  prediction_id: string | null
  lake_research_task_id?: string | null
  screen_task_id?: string | null
  lake_research_evidence?: LakeResearchEvidence | null
  universe_size?: number
  fusion_summary?: { aligned: number; divergent: number; partial: number; vetoed?: number }
  counts: { total: number; selected: number; evaluated: number; unassessed: number }
  completion: 'complete' | 'partial' | 'unassessed'
  candidates: JointCandidate[]
  joint_order: string[]
  restrictions: string[]
}

export type JointDetail = {
  task_id: string
  status: string
  error_code: string | null
  result: JointResult | null
  request: {
    as_of: string
    candidate_limit: number
    evidence_profile?: 'bars_v1' | 'pit_rich_v2'
    blind_eval?: boolean
  }
  children: { task_id: string; status: string; reason: string | null; quant_rank: number }[]
  input_sha256: string
}

export type JointEntry = {
  task_id: string
  status: string
  phase: string
  completion: string | null
  integrity_valid: boolean
  can_cancel: boolean
}

export type JointQuote = {
  precheck_token: string
  candidate_count: number
  output_token_upper: number
  estimated_amount: string
  currency: string
  candidates: JointCandidate[]
  mapping: MapVersion
}

export type JointDraft = {
  id: string
  parent_task_id: string
  as_of: string
  executable: false
  instruments: string[]
  report_sha256: string
  candidates: JointCandidate[]
  mapping: MapVersion
}

export type DraftIndex = { id: string; parent_task_id: string; integrity_valid: boolean }
