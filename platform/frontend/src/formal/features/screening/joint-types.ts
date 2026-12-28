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
  }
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
  selected: boolean
  ai_status: string
  reason: string | null
  label: string | null
  joint_score: number | null
  joint_rank: number | null
  child_task_id: string | null
  evidence_sha256: string
  citations: Record<string, unknown>[]
  evidence: { available_at: string; bars: { date: string; open: number; close: number }[] }
}

export type JointResult = {
  mode?: string
  source_kind?: 'lake_research' | 'prediction'
  parent_task_id: string
  as_of: string
  mapping: MapVersion
  prediction_id: string | null
  lake_research_task_id?: string | null
  lake_research_evidence?: LakeResearchEvidence | null
  universe_size?: number
  fusion_summary?: { aligned: number; divergent: number; partial: number }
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
  request: { as_of: string; candidate_limit: number }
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
