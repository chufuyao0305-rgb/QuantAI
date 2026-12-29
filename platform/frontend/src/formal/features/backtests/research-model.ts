import type { Metrics } from './compare-types'

export type RunConfig = { engine?: string; strategy_version_id?: string; pit_dataset_id?: string; lake_config?: { start_date?: string; end_date?: string; universe_size?: number; symbols?: string[] } }
export type ResearchResult = {
  synthetic?: boolean; mode?: string; kind?: string
  strategy?: { id?: string; name?: string; kind?: string; params?: Record<string, unknown>; [key: string]: unknown }
  strategy_version_id?: string
  manifest?: { engine?: string; dates?: { start?: string; end?: string }; universe?: string[]; initial_cash?: number; benchmark?: string; data_snapshot?: unknown; metric_schema?: Record<string, unknown>; [key: string]: unknown }
  standard_metrics?: Metrics & { schema?: Record<string, unknown> }
  backtest_metrics?: Metrics & { schema?: Record<string, unknown> }
  unified_summary?: { engine?: string; metrics?: Record<string, unknown>; execution_profile?: Record<string, unknown> }
  metrics?: { orders?: number; sessions?: number; final_cash?: number; final_equity?: number; return_rate?: number; benchmark_total_return?: number | null; excess_return?: number | null; [key: string]: number | null | undefined }
  equity?: { date: string; cash: number; equity?: number }[]
  benchmark?: { name?: string; total_return?: number; curve?: { date: string; benchmark: number }[] } | null
  execution?: Record<string, unknown>
  input_evidence?: { dataset_version_id?: string; dataset_sha256?: string; as_of?: string; pit_dataset_id?: string; instrument_count?: number; valuation_source?: string | null; source?: string; price_basis?: string }
  risks?: string[]; uncertainties?: string[]; universe_rule?: string | null
  reconciliation?: { passed: boolean; equity_max_rel_diff: number; lot_violations: number; fills: number } | null
  orders?: { side: string; instrument_id: string; date: string; price: number; shares: number; fee: number }[]
  blocked_orders?: { date?: string; instrument_id?: string; side?: string; reason?: string; [key: string]: unknown }[]
}

const finite = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v)

export function metricSet(r?: ResearchResult | null) { return r?.standard_metrics ?? r?.backtest_metrics }

// A present standardized metric (including a null with a reason) takes precedence over legacy fields.
export function metric(r: ResearchResult | null | undefined, key: string): number | null {
  const entry = metricSet(r)?.values[key]
  if (entry) return finite(entry.value) ? entry.value : null
  const unified = r?.unified_summary?.metrics
  if (unified && key in unified) return finite(unified[key]) ? unified[key] as number : null
  const legacy = r?.metrics?.[key === 'total_return' ? 'return_rate' : key]
  return finite(legacy) ? legacy : null
}

export function formatValue(value: unknown, language: string, unit: 'ratio' | 'number' | 'pp' = 'number') {
  if (!finite(value)) return '—'
  return new Intl.NumberFormat(language.startsWith('zh') ? 'zh-CN' : 'en-US', {
    ...(unit === 'ratio' ? { style: 'percent' as const } : {}), maximumFractionDigits: 2,
  }).format(unit === 'pp' ? value * 100 : value) + (unit === 'pp' ? ' pp' : '')
}

export function engineOf(r?: ResearchResult | null, config?: RunConfig) {
  return config?.engine ?? r?.manifest?.engine ?? r?.unified_summary?.engine ?? ''
}

export function periodOf(r?: ResearchResult | null, config?: RunConfig) {
  return [config?.lake_config?.start_date ?? r?.manifest?.dates?.start ?? r?.equity?.[0]?.date,
    config?.lake_config?.end_date ?? r?.manifest?.dates?.end ?? r?.equity?.at(-1)?.date]
}

export function initialCash(r: ResearchResult) {
  const value = metricSet(r)?.initial_point?.equity ?? r.manifest?.initial_cash ?? r.execution?.account
  return finite(value) && value > 0 ? value : null
}

export function retestQuery(strategyId: string, config?: RunConfig, result?: ResearchResult | null) {
  const q = new URLSearchParams({ strategy: strategyId })
  const engine = engineOf(result, config)
  if (engine) q.set('engine', engine)
  if (config?.strategy_version_id) q.set('version', config.strategy_version_id)
  const dataset = config?.pit_dataset_id ?? result?.input_evidence?.pit_dataset_id
  if (dataset) q.set('dataset', dataset)
  if (config?.lake_config) {
    const c = config.lake_config
    if (c.start_date) q.set('start', c.start_date)
    if (c.end_date) q.set('end', c.end_date)
    if (c.universe_size) q.set('size', String(c.universe_size))
    if (c.symbols) q.set('symbols', c.symbols.join(','))
  }
  q.set('retained', '1')
  return '/backtests/new?' + q.toString()
}
