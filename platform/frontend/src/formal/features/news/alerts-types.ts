export type NewsArticle = {
  id: string
  sha256: string
  content: {
    title: Record<string, string>
    summary: Record<string, string>
    body: Record<string, string> | null
    instruments: string[]
    origin?: string
  }
  annotation: {
    algorithm: string
    label: string
    matched_terms: string[]
    coverage: { matched_occurrences: number; token_count: number }
    score?: number
    event_type?: string
    impact_level?: string
    event_terms?: string[]
    negated_terms?: string[]
  }
  sources: {
    id: string
    source_id: string
    canonical_uri: string
    published_at: string
    available_at: string
    retrieved_at: string
  }[]
  as_of: string
}

export type AlertVersion = {
  id: string
  ordinal: number
  config: {
    kind: string
    instrument: string | null
    comparator: string
    threshold: string
    label: string | null
    lookback_days: number | null
  }
}

export type AlertRule = {
  id: string
  name: string
  account_id: string
  enabled: boolean
  muted_until: string | null
  control_revision: number
  versions: AlertVersion[]
}

export type AlertObservation = {
  kind: string
  instrument: string | null
  value: string
  threshold: string
  comparator: string
  source: { account_id: string; as_of: string; items?: { id: string; sha256: string }[] }
}

export type AlertDetail = {
  id: string
  sha256: string
  payload: {
    rule_version: { id: string; name: string }
    observation: AlertObservation
    observed_at: string
    evaluated_at: string
  }
  acknowledged_at: string | null
  delivery: {
    id: string
    task_id: string
    status: string
    error_code: string | null
    generation: number
    can_retry: boolean
  } | null
}

export type AlertEvaluation = {
  task_id: string
  status: string
  error_code: string | null
  as_of: string
  result: {
    outcomes: { rule_version_id: string; decision: string; observation: AlertObservation; alert_id: string | null }[]
  } | null
}

export type InboxNotice = {
  id: string
  read_at: string | null
  created_at: string
  payload: {
    alert_id: string
    rule_name: string
    metric: string
    value: string
    threshold: string
    comparator: string
    observed_at: string
  }
}

export type AlertEntry = { id: string; integrity_valid: boolean; alert: AlertDetail | null }
export type EvaluationEntry = { task_id: string; status: string; integrity_valid: boolean }
export type InboxEntry = { id: string; integrity_valid: boolean; notification: InboxNotice | null }
export type AccountEntry = { id: string; name: string; integrity_valid: boolean }
export type AlertRuleEntry = { id: string; name: string; integrity_valid: boolean; rule: AlertRule | null }
export type ImportTask = { id: string; status: string; public: boolean }

export const NEWS_INSTRUMENTS = ['CN:SZ:000001', 'CN:SH:600519', 'CN:SH:600036', 'CN:SZ:300750']
export const NEWS_LABELS = ['positive', 'negative', 'mixed', 'neutral', 'unassessed']
export const NEWS_SOURCES = ['cls', 'wallstreetcn', 'cninfo', 'eastmoney', 'fixture']
export const PER_STOCK_SOURCES = ['cninfo', 'eastmoney']

export const RULE_KINDS = ['price_close', 'position_weight', 'cash_available', 'account_drawdown', 'daily_loss', 'news_label']
export const ACCOUNT_LEVEL_KINDS = ['cash_available', 'account_drawdown', 'daily_loss']
/** Backend stores these thresholds as 0–1 ratios; the UI edits them as percentages. */
export const RATIO_KINDS = ['position_weight', 'account_drawdown', 'daily_loss']
export const MUTE_OPTIONS = [15, 30, 60, 120, 240, 1440]

const trimDecimal = (v: string) => (v.includes('.') ? v.replace(/0+$/, '').replace(/\.$/, '') : v)
export const percentToRatio = (pct: string) => trimDecimal((Number(pct) / 100).toFixed(6))
export const ratioToPercent = (ratio: string) => trimDecimal((Number(ratio) * 100).toFixed(4))

export const isPublicNews = (n: NewsArticle) => n.content.origin === 'public_scraped'
export const newsLabelKey = (n: NewsArticle) => (isPublicNews(n) ? 'm4c_cnlabel_' : 'm4c_label_') + n.annotation.label
export const shanghaiNow = () => new Date(Date.now() + 8 * 3600_000).toISOString().slice(0, 19)
export const isPendingStatus = (s: string) => ['queued', 'running', 'cancel_requested'].includes(s)

export function statusColor(status: string): string | undefined {
  if (status === 'succeeded' || status === 'complete' || status === 'filled' || status === 'enabled') return 'success'
  if (['failed', 'cancelled', 'error', 'blocked'].includes(status)) return 'error'
  if (['queued', 'running', 'cancel_requested', 'retry_wait', 'partial', 'open'].includes(status)) return 'processing'
  return undefined
}
