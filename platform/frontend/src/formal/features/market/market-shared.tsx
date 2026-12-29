import { useEffect, useState, type CSSProperties, type ReactNode } from 'react'
import { Dropdown, Select, Button, message, Tag } from 'antd'
import { StarFilled, StarOutlined } from '@ant-design/icons'
import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { useLoad } from '../../kit'
import i18n from '../../i18n'
import './market.css'

export type Num = number | null | undefined

export type Quote = {
  instrument_id: string
  lake_id: string | null
  market: string
  local_symbol: string
  name: string
  industry: string
  board: string
  status: string
  successor?: string | null
  currency: string
  trade_date?: string | null
  open?: Num; high?: Num; low?: Num; close?: Num; prev_close?: Num; change?: Num
  volume?: Num; turnover?: Num
  return_1?: Num; return_5?: Num; return_20?: Num
  volume_ratio_5?: Num; volatility_5?: Num; rsi_14?: Num; ma_ratio_5_20?: Num
  pe_ttm?: Num; pb_mrq?: Num; ps_ttm?: Num
  turnover_pct?: Num; mcap_yi?: Num; main_net_wan?: Num
  is_st?: boolean | null; suspended?: boolean | null
}

export type QuotePage = {
  as_of: string | null
  source_id: string
  moneyflow_date: string | null
  restrictions: string[]
  total: number
  page: number
  page_size: number
  industries: string[]
  items: Quote[]
}

export type LiveQuote = {
  lake_id: string
  price: number
  prev_close: Num
  open?: Num; high?: Num; low?: Num
  change: Num
  change_pct: Num
  amount: Num
  volume: Num
  turnover_pct?: Num
  pe_ttm?: Num
  pb?: Num
  mcap_yi?: Num
  as_of: string | null
}

export type LiveResponse = { available: boolean; items: Record<string, LiveQuote> }

export type WatchItem = {
  instrument_id: string
  local_symbol: string
  market: string
  name?: string
  industry?: string
  lake_id?: string | null
  added_at?: string | null
  note: string
  etag: string
  quote: { trade_date: string; close: string; previous_close: string; volume_shares: string; turnover_amount: string } | null
}
export type WatchGroup = { id: string; name: string; items: WatchItem[] }

export function useMkt() {
  const { t } = useTranslation('formal')
  return (key: string, opts?: Record<string, unknown>) => t('mkt.' + key, opts ?? {}) as string
}

const ok = (v: Num): v is number => typeof v === 'number' && Number.isFinite(v)

export function num(v: Num, digits = 2) {
  return ok(v) ? v.toLocaleString(undefined, { minimumFractionDigits: digits, maximumFractionDigits: digits }) : '—'
}

export function pct(v: Num, digits = 2, signed = true) {
  if (!ok(v)) return '—'
  const s = (v * 100).toFixed(digits)
  return (signed && v > 0 ? '+' : '') + s + '%'
}

export function tone(v: Num) {
  return !ok(v) || Math.abs(v) < 1e-9 ? 'flat' : v > 0 ? 'up' : 'down'
}

export function Change({ value, digits = 2 }: { value: Num; digits?: number }) {
  if (!ok(value)) return <span className="qa-dim">—</span>
  return <span className={'qa-tabnum ' + tone(value)}>{pct(value, digits)}</span>
}

/** Compact amount. `v` is in base units (yuan or shares). */
export function amount(v: Num) {
  if (!ok(v)) return '—'
  const a = Math.abs(v)
  if (i18n.language === 'en') {
    return new Intl.NumberFormat('en', { notation: 'compact', maximumFractionDigits: 2 }).format(v)
  }
  if (a >= 1e12) return (v / 1e12).toFixed(2) + '万亿'
  if (a >= 1e8) return (v / 1e8).toFixed(2) + '亿'
  if (a >= 1e4) return (v / 1e4).toFixed(2) + '万'
  return v.toFixed(0)
}

export const wan = (v: Num) => (ok(v) ? v * 1e4 : null)
export const yi = (v: Num) => (ok(v) ? v * 1e8 : null)
export const percentPoints = (v: Num) => (ok(v) ? v / 100 : null)

export function Flow({ value }: { value: Num }) {
  if (!ok(value)) return <span className="qa-dim">—</span>
  return <span className={'qa-tabnum ' + tone(value)}>{(value > 0 ? '+' : '') + amount(value)}</span>
}

export function useIndustry() {
  const m = useMkt()
  return (v?: string | null) => (!v || v.toUpperCase() === 'UNKNOWN' ? m('unknownIndustry') : v)
}

export function stockPath(id: string) {
  return '/stocks/' + encodeURIComponent(id)
}

export function StockLink({ id, children }: { id?: string | null; children: ReactNode }) {
  if (!id) return <span>{children}</span>
  return <Link to={stockPath(id)} className="qa-link">{children}</Link>
}

export function StatusTags({ q }: { q: Quote }) {
  const m = useMkt()
  return (
    <>
      {q.suspended && q.status === 'listed' ? <Tag className="mkt-tag">{m('suspended')}</Tag> : null}
      {q.status === 'delisted' || q.status === 'migrated' ? <Tag color="orange" className="mkt-tag">{m('status.' + q.status)}</Tag> : null}
    </>
  )
}

export function useMarketError() {
  const { t } = useTranslation()
  const m = useMkt()
  const { onExpired } = useFormal()
  return (e: unknown) => {
    if (e === 'expired') {
      onExpired()
      return ''
    }
    const code = typeof e === 'string' ? e : 'unavailable'
    if (i18n.exists('mkt.err.' + code, { ns: 'formal' })) return m('err.' + code)
    if (i18n.exists(code, { ns: 'identity' })) return t(code)
    return t('unavailable')
  }
}

export function useWatchlists() {
  const { api } = useFormal()
  const m = useMkt()
  const fail = useMarketError()
  const [msg, holder] = message.useMessage()
  const groups = useLoad<{ items: WatchGroup[] }>('watchlists')
  const [busy, setBusy] = useState(false)
  const list = groups.data?.items ?? []

  async function run(task: () => Promise<unknown>, success?: string) {
    setBusy(true)
    try {
      await task()
      if (success) void msg.success(success)
      return true
    } catch (e) {
      const text = fail(e)
      if (text) void msg.error(text)
      return false
    } finally {
      setBusy(false)
      groups.reload()
    }
  }

  const memberOf = (id: string) => list.filter((g) => g.items.some((i) => i.instrument_id === id))

  function add(id: string, group?: WatchGroup) {
    return run(async () => {
      const target = group ?? list[0] ?? await api<WatchGroup>('watchlists', { name: m('defaultGroup') })
      await api(`watchlists/${target.id}/items/${id}`, { note: '' }, undefined, 'PUT')
      void msg.success(m('watchAdded', { group: target.name }))
    })
  }

  function remove(id: string) {
    return run(async () => {
      for (const g of memberOf(id)) {
        const item = g.items.find((i) => i.instrument_id === id)!
        await api(`watchlists/${g.id}/items/${id}`, {}, undefined, 'DELETE', item.etag)
      }
    })
  }

  return { groups, list, memberOf, add, remove, busy, holder }
}

export function WatchButton({ w, id, compact }: { w: ReturnType<typeof useWatchlists>; id: string; compact?: boolean }) {
  const { can } = useFormal()
  const m = useMkt()
  if (!can('watchlists.manage')) return null
  const on = w.memberOf(id).length > 0
  const label = on ? m('watched') : compact ? m('watch') : m('addWatch')
  const props = {
    size: 'small' as const,
    type: compact ? ('text' as const) : ('default' as const),
    icon: on ? <StarFilled style={{ color: 'var(--qa-warn)' }} /> : <StarOutlined />,
    title: on ? m('remove') : m('addWatch'),
    'aria-label': on ? m('remove') : m('addWatch'),
    disabled: w.busy,
  }
  if (!on && w.list.length > 1) {
    return (
      <Dropdown trigger={['click']} menu={{ items: w.list.map((g) => ({ key: g.id, label: g.name, onClick: () => void w.add(id, g) })) }}>
        <Button {...props}>{compact ? null : label}</Button>
      </Dropdown>
    )
  }
  return <Button {...props} onClick={() => void (on ? w.remove(id) : w.add(id))}>{compact ? null : label}</Button>
}

export const quoteLabel = (q: Pick<Quote, 'local_symbol' | 'name'>) => [q.local_symbol, q.name].filter(Boolean).join(' ')

/** Remote-searching security picker over the quotes endpoint. */
export function StockPicker({ value, onChange, onPick, style }: {
  value?: string
  onChange: (id: string | undefined) => void
  onPick?: (q: Quote) => void
  style?: CSSProperties
}) {
  const m = useMkt()
  const { api, onExpired } = useFormal()
  const [query, setQuery] = useState('')
  const [items, setItems] = useState<Quote[]>([])
  const [chosen, setChosen] = useState<Quote>()
  const [loading, setLoading] = useState(false)
  useEffect(() => {
    let stale = false
    const timer = setTimeout(() => {
      setLoading(true)
      api<QuotePage>('market/quotes?page_size=20&query=' + encodeURIComponent(query.trim()))
        .then((r) => { if (!stale) setItems(r.items ?? []) })
        .catch((e) => { if (e === 'expired') onExpired(); if (!stale) setItems([]) })
        .finally(() => { if (!stale) setLoading(false) })
    }, 200)
    return () => { stale = true; clearTimeout(timer) }
  }, [api, onExpired, query])
  const options = chosen && !items.some((i) => i.instrument_id === chosen.instrument_id) ? [chosen, ...items] : items
  return (
    <Select
      showSearch
      allowClear
      filterOption={false}
      value={value || undefined}
      onSearch={setQuery}
      loading={loading}
      placeholder={m('pickStock')}
      aria-label={m('pickStock')}
      style={{ minWidth: 260, ...style }}
      data-testid="stock-picker"
      options={options.map((q) => ({ value: q.instrument_id, label: quoteLabel(q) }))}
      onChange={(id?: string) => {
        const q = options.find((o) => o.instrument_id === id)
        setChosen(q)
        setQuery('')
        onChange(id)
        if (q) onPick?.(q)
      }}
    />
  )
}

export function Sparkline({ values, color }: { values: number[]; color: string }) {
  if (values.length < 2) return null
  const lo = Math.min(...values), hi = Math.max(...values)
  const pts = values.map((v, i) => `${(i / (values.length - 1)) * 100},${28 - ((v - lo) / (hi - lo || 1)) * 26}`).join(' ')
  return (
    <svg viewBox="0 0 100 30" preserveAspectRatio="none" className="mkt-spark" aria-hidden>
      <polyline points={pts} fill="none" stroke={color} strokeWidth={1.5} vectorEffect="non-scaling-stroke" />
    </svg>
  )
}

export const SERIES_COLORS = ['#3b82f6', '#f59e0b', '#14b8a6', '#a855f7', '#ec4899', '#64748b']

export function LineSeries({ series, format, height = 220 }: {
  series: { key: string; label: string; points: { date: string; value: number }[] }[]
  format: (v: number) => string
  height?: number
}) {
  const [box, setBox] = useState<HTMLDivElement | null>(null)
  const [W, setWidth] = useState(800)
  useEffect(() => {
    if (!box) return
    const ro = new ResizeObserver(([e]) => { if (e.contentRect.width > 0) setWidth(Math.round(e.contentRect.width)) })
    ro.observe(box)
    return () => ro.disconnect()
  }, [box])
  const dates = [...new Set(series.flatMap((s) => s.points.map((p) => p.date)))].sort()
  if (dates.length < 2) return null
  const all = series.flatMap((s) => s.points.map((p) => p.value))
  const lo = Math.min(...all), hi = Math.max(...all)
  const H = height, B = 20
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => lo + (hi - lo) * f)
  const L = 12 + Math.max(...ticks.map((v) => [...format(v)].reduce((w, ch) => w + (ch.charCodeAt(0) > 255 ? 11 : 6.5), 0)))
  const index = new Map(dates.map((d, i) => [d, i]))
  const x = (d: string) => L + ((index.get(d) ?? 0) / (dates.length - 1)) * (W - L - 8)
  const y = (v: number) => 8 + (1 - (v - lo) / (hi - lo || 1)) * (H - B - 8)
  return (
    <div className="mkt-lines" ref={setBox}>
      <div className="mkt-legend">
        {series.map((s, i) => {
          const last = s.points[s.points.length - 1]
          return (
            <span key={s.key}>
              <i style={{ background: SERIES_COLORS[i % SERIES_COLORS.length] }} />
              {s.label} {last ? format(last.value) : ''}
            </span>
          )
        })}
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={series.map((s) => s.label).join(', ')}>
        {ticks.map((v, i) => (
          <g key={i}>
            <line x1={L} x2={W - 8} y1={y(v)} y2={y(v)} stroke="var(--qa-border)" />
            <text x={L - 6} y={y(v) + 4} textAnchor="end" fontSize={11} fill="var(--qa-text-3)">{format(v)}</text>
          </g>
        ))}
        <text x={L} y={H - 4} fontSize={11} fill="var(--qa-text-3)">{dates[0]}</text>
        <text x={W - 8} y={H - 4} textAnchor="end" fontSize={11} fill="var(--qa-text-3)">{dates[dates.length - 1]}</text>
        {series.map((s, i) => (
          <polyline key={s.key} fill="none" strokeWidth={1.8} stroke={SERIES_COLORS[i % SERIES_COLORS.length]}
            points={s.points.map((p) => `${x(p.date).toFixed(1)},${y(p.value).toFixed(1)}`).join(' ')} />
        ))}
      </svg>
    </div>
  )
}

export function LicenseNote() {
  const m = useMkt()
  return <span className="qa-dim qa-small" title="scraped_public_unlicensed · personal_only">{m('license')}</span>
}
