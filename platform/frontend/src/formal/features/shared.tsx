import i18n from '../i18n'
import { Link } from 'react-router-dom'
import { ArrowLeftOutlined } from '@ant-design/icons'
import { useRef, useEffect } from 'react'

export function term(t: (key: string) => string, value: string): string {
  return i18n.exists(value, { ns: 'identity' }) ? t(value) : value
}

export function short(value: string | null | undefined, n = 12): string {
  if (!value) return '—'
  return value.length > n ? value.slice(0, n) + '…' : value
}

export function BackLink({ to, label }: { to: string; label: string }) {
  return (
    <Link to={to} className="qa-link">
      <ArrowLeftOutlined /> {label}
    </Link>
  )
}

/* ------------------------------------------------------------------ */
/* 市场行情 · 证券目录                                                  */
/* ------------------------------------------------------------------ */
export type Mapping = { alias_id: string; provider: string; provider_symbol: string; valid_from: string; valid_to: string }

export type Instrument = {
  instrument_id: string
  market: string
  local_symbol: string
  asset_type: string
  currency: string
  status: string
  mappings: Mapping[]
}

/* ------------------------------------------------------------------ */
/* 个股详情 · 历史日线                                                  */
/* ------------------------------------------------------------------ */
export type BarsResponse = {
  instrument_id: string
  market: string
  local_symbol: string
  snapshot_id: string
  source_id: string
  version: number
  price_basis: string
  currency: string
  coverage?: { start: string; end: string }
  items: {
    trade_date: string
    open: string
    high: string
    low: string
    close: string
    previous_close: string
    volume_shares: string
    turnover_amount: string
  }[]
}

export type DailyQuote = BarsResponse['items'][number] & { source_id?: string; currency?: string }

export function DailyChange({ quote }: { quote?: DailyQuote }) {
  const close = Number(quote?.close)
  const previous = Number(quote?.previous_close)
  if (!Number.isFinite(close) || !Number.isFinite(previous) || previous <= 0) return <>—</>
  const change = (close / previous - 1) * 100
  return <span className={change > 0 ? 'up' : change < 0 ? 'down' : 'flat'}>
    {new Intl.NumberFormat(undefined, { signDisplay: 'exceptZero', maximumFractionDigits: 2 }).format(change)}%
  </span>
}

/* ------------------------------------------------------------------ */
/* 任务 / AI 运行详情                                                  */
/* ------------------------------------------------------------------ */
export type TaskEvent = { seq: number; attempt: number; type: string; created_at?: string; payload?: { node_id?: string; kind?: string } }

export type TaskDetailData = {
  task_id: string
  run_id: string
  workspace_id: string
  operation: string
  status: string
  attempt: number
  error_code: string | null
  input_hash: string
  sha256: string | null
  created_at?: string
  result: Record<string, unknown> | null
  events: TaskEvent[]
}

/* ------------------------------------------------------------------ */
/* 策略详情                                                            */
/* ------------------------------------------------------------------ */
export type Strategy = {
  id: string
  name: string
  kind: string
  params: Record<string, unknown>
  input_hash: string
  created_at: string
  version_id: string
  provenance: { report_id?: string; [key: string]: unknown }
}

export type PaperOrder = {
  id: string
  sequence: number
  instrument: string
  side: string
  quantity: number
  filled: number
  limit_price: string
  tif: string
  status: string
  reserved_cash: string
}

export type ReportItem = { id: string; created_at: string; sha256: string }

export function errorLabel(t: (key: string) => string, code: string, fallback: string): string {
  return code && i18n.exists(code, { ns: 'identity' }) ? t(code) : fallback
}

export const ACTIVE = ['queued', 'running', 'cancel_requested', 'retry_wait']

/** 仅在页面挂载期间轮询真实任务状态。 */
export function useAutoReload(reload: () => void, active: boolean, ms: number) {
  const ref = useRef(reload)
  ref.current = reload
  useEffect(() => {
    if (!active) return
    const timer = setInterval(() => ref.current(), ms)
    return () => clearInterval(timer)
  }, [active, ms])
}

export function errorKey(e: unknown, onExpired: () => void, fallback: string): string {
  if (e === 'expired') {
    onExpired()
    return ''
  }
  return typeof e === 'string' && i18n.exists(e, { ns: 'identity' }) ? e : fallback
}
