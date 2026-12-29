import { useTranslation } from 'react-i18next'
import { PaperOrder } from '../shared'

export function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t, i18n: instance } = useTranslation()
  return { tn, tf, t, instance }
}

export function statusColor(status: string): string | undefined {
  if (status === 'succeeded' || status === 'complete' || status === 'filled' || status === 'enabled') return 'success'
  if (['failed', 'cancelled', 'error', 'blocked'].includes(status)) return 'error'
  if (['queued', 'running', 'cancel_requested', 'retry_wait', 'partial', 'open'].includes(status)) return 'processing'
  return undefined
}

export type PaperRule = {
  id: string
  sha256: string
  config: { name: string; fee_rate: string; minimum_fee: string; participation: string; version: string }
}

export type PaperAccountListItem = {
  id: string
  name: string
  integrity_valid: boolean
}

export type PaperAccount = {
  id: string
  name: string
  session: number
  as_of: string
  cash: string
  reserved_cash: string
  available_cash: string
  equity: string
  rule: PaperRule
  snapshot_sha256: string
  ledger_sha256: string
  pending_task_id: string | null
  can_advance: boolean
  mode?: string
  price_basis?: string
  holdings?: { instrument: string; quantity: number; sellable: number; reserved: number; market_value: string }[]
  orders: PaperOrder[]
  total_orders: number
  positions: { instrument: string; quantity: number; sellable: number; reserved: number; market_value: string }[]
  bars: {
    instrument_id: string
    date: string
    open: number
    close: number
    suspended: boolean
    buy_blocked: boolean
    sell_blocked: boolean
  }[]
}

export type PaperEntry = {
  sha256: string
  payload: {
    seq: number
    kind: string
    session: number
    cash_delta: string
    reserve_delta: string
    quantity_delta: number
    sell_reserve_delta: number
    order_id: string | null
  }
}

export type PaperTask = {
  id: string
  status: string
  error_code: string | null
}
