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

export type JointModel = { id: string; name: string; max_output_tokens: number }

export type Prediction = { id: string; as_of: string }

export type JointCandidate = {
  assessment?: string
  instrument: string
  raw_score: number
  quant_rank: number
  quant_score: number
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
  parent_task_id: string
  as_of: string
  mapping: MapVersion
  prediction_id: string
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
