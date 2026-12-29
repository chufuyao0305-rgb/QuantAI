import type { ResearchResult, RunConfig } from './research-model'
/* ------------------------------------------------------------------ */
/* 策略版本与回测比较 - 类型与工具函数                                  */
/* ------------------------------------------------------------------ */

export type Family = { id: string; name: string; kind: string }

export type StrategyVersion = {
  id: string
  family_id: string
  ordinal: number
  parent_version_id: string | null
  sha256: string
  config: {
    name: string
    kind: string
    params: { window?: number; topk?: number; n_drop?: number }
    provenance: Record<string, unknown>
  }
}

export type Metric = { value: number | null; reason: string | null; unit: string }

export type Metrics = {
  values: Record<string, Metric>
  initial_point?: { equity: number; drawdown: number }
  curve: { date: string; equity: number; drawdown: number }[]
}

export type Manifest = { strategy?: StrategyVersion['config']; currency?: string; [key: string]: unknown }

export type CompareRef = { kind: 'backtest' | 'prediction_backtest'; run_id: string }

export type CompareRun = {
  task_id: string
  kind: CompareRef['kind']
  status: string
  can_cancel: boolean
  strategy_name?: string
  strategy_ordinal?: number
  config?: RunConfig
  result?: ResearchResult & {
    manifest?: Manifest
    standard_metrics?: Metrics
    strategy_version_id?: string
    reproduced_from?: string | null
  }
}

export type CompareReport = {
  comparison_id: string
  members: (CompareRef & {
    manifest: Manifest | null
    strategy_version_id: string | null
    reproduced_from: string | null
    metrics: Metrics
    result_sha256: string
    reason: string | null
    original_metrics?: Record<string, unknown>
  })[]
  comparability: {
    comparable: boolean
    differences: { field: string; reason: string; values: unknown[] }[]
  }
  restrictions: string[]
}

export type ReportIndex = {
  id: string
  created_at: string
  members: number
  comparable: boolean
  integrity_valid?: boolean
}

export function statusColor(status: string): string | undefined {
  if (status === 'succeeded' || status === 'complete' || status === 'confirmed' || status === 'ready') return 'success'
  if (status === 'failed' || status === 'cancelled' || status === 'blocked' || status === 'stale' || status === 'invalid')
    return 'error'
  if (['queued', 'running', 'cancel_requested', 'evaluating', 'partial', 'retry_wait'].includes(status))
    return 'processing'
  return undefined
}

export function compareRunRoute(r: CompareRef) {
  return r.kind === 'backtest' ? 'backtests' : 'prediction-backtests'
}
