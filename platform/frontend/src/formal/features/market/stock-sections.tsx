import { useState } from 'react'
import { Alert, Segmented, Table } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { KpiCard, KpiRow, Panel } from '../../kit'
import { useFormal } from '../../context'
import type { Instrument } from '../shared'
import {
  amount, Change, Flow, LineSeries, num, pct, percentPoints, StockLink, tone, useIndustry, useMkt, wan,
  type Num, type Quote,
} from './market-shared'
import { StockFundamentals } from './stock-panels'

export type Fundamental = {
  report_period: string; disclosed_at: string; source: string
  roe: Num; np_margin: Num; gp_margin: Num; net_profit: Num; eps_ttm: Num; revenue: Num
  net_profit_yoy: Num; revenue_yoy: Num; equity_yoy: Num; debt_to_assets: Num; current_ratio: Num; cfo_to_np: Num
}
export type FlowRow = { trade_date: string; close: Num; change_pct: Num; turnover_pct: Num; volume_ratio: Num; main_net_wan: Num }
export type MarginRow = { trade_date: string; rz_balance: Num; rz_buy: Num; rz_net_buy: Num; rq_balance: Num }
export type Peer = { lake_id: string; instrument_id: string | null; name: string; close: Num; return_1: Num; pe_ttm: Num }
export type Profile = {
  instrument: Instrument & { lake_id: string | null }
  quote: Quote
  as_of: string
  lifecycle: { status?: string; successor?: string | null; successor_id?: string | null; predecessor?: string | null; last_date?: string | null; ipo_date?: string | null }
  percentiles: Record<string, { value: number; percentile: number; n: number }>
  valuation: { as_of: string | null; sessions: number; pe_percentile: Num; pb_percentile: Num; series: { date: string; pe_ttm: Num; pb_mrq: Num }[] } | null
  fundamentals: Fundamental[]
  moneyflow: FlowRow[]
  margin: MarginRow[]
  peers: Peer[]
  sector: { industry: string; count: number; return_1: Num; rank: number | null } | null
  live_available: boolean
}
export type Bar = {
  trade_date: string; open: number; high: number; low: number; close: number
  previous_close: Num; volume_shares: number; turnover_amount: Num; change: Num
}
export type KlineEvent = { date: string; kind: 'ex_rights' | 'code_change'; ratio?: number; predecessor?: string }
export type Kline = {
  instrument_id: string; source_id: string; snapshot_id?: string; price_basis: 'raw' | 'qfq' | 'hfq'; currency: string
  adjustment: string; predecessor?: string | null; coverage: { start: string; end: string } | null; events: KlineEvent[]; items: Bar[]
}

const share = (v: Num) => pct(v, 1, false)

export function ValuationPanel({ p }: { p: Profile }) {
  const m = useMkt()
  const [picked, setField] = useState<'pe_ttm' | 'pb_mrq'>()
  const usable = (f: 'pe_ttm' | 'pb_mrq') => (p.valuation?.series ?? []).filter((s) => s[f] != null && (s[f] as number) > 0).length > 1
  const field = picked ?? (usable('pe_ttm') || !usable('pb_mrq') ? 'pe_ttm' : 'pb_mrq')
  const v = p.valuation
  const q = p.quote
  const foot = (hist: Num, key: string) => (
    <>
      {hist != null && <div>{m('histPct', { n: v?.sessions, p: share(hist) })}</div>}
      {p.percentiles[key] && <div>{m('mktPct', { p: share(p.percentiles[key].percentile) })}</div>}
    </>
  )
  const points = (v?.series ?? []).filter((s) => s[field] != null && (s[field] as number) > 0).map((s) => ({ date: s.date, value: s[field] as number }))
  return (
    <Panel title={m('valuation')} testId="stock-valuation" extra={v?.as_of && <span className="qa-dim qa-small">{m('valuationAsOf', { date: v.as_of })}</span>}>
      {q.pe_ttm == null && q.pb_mrq == null && !v?.series.length ? <Alert type="info" showIcon message={m('noValuation')} /> : (
        <>
          <KpiRow>
            <KpiCard label={m('pe')} value={num(q.pe_ttm)} foot={foot(v?.pe_percentile, 'pe_ttm')} />
            <KpiCard label={m('pb')} value={num(q.pb_mrq)} foot={foot(v?.pb_percentile, 'pb_mrq')} />
            {q.ps_ttm != null && <KpiCard label={m('ps')} value={num(q.ps_ttm)} />}
            {q.mcap_yi != null && <KpiCard label={m('mcap')} value={amount(q.mcap_yi * 1e8)} />}
          </KpiRow>
          {(usable('pe_ttm') || usable('pb_mrq')) && (
            <div className="qa-mt12">
              <Segmented size="small" className="qa-mb8" value={field} onChange={(x) => setField(x as typeof field)}
                options={[{ value: 'pe_ttm', label: m('pe') }, { value: 'pb_mrq', label: m('pb') }]} />
              <LineSeries height={180} format={(x) => x.toFixed(1)} series={[{ key: field, label: m(field === 'pe_ttm' ? 'pe' : 'pb'), points }]} />
            </div>
          )}
        </>
      )}
    </Panel>
  )
}

export function FinancialPanel({ p }: { p: Profile }) {
  const m = useMkt()
  if (!p.fundamentals.length) return <StockFundamentals instrumentId={p.instrument.instrument_id} ready />
  const rows = p.fundamentals
  const last = rows[0]
  const opt = (key: keyof Fundamental, title: string, render: (v: Num) => string | JSX.Element): ColumnsType<Fundamental> =>
    rows.some((r) => r[key] != null) ? [{ title, dataIndex: key, align: 'right', render }] : []
  const cols: ColumnsType<Fundamental> = [
    { title: m('period'), dataIndex: 'report_period', fixed: 'left', width: 100 },
    { title: m('disclosed'), dataIndex: 'disclosed_at', width: 100 },
    ...opt('revenue', m('revenue'), amount),
    ...opt('revenue_yoy', m('revYoy'), (v) => <Change value={v} digits={1} />),
    ...opt('net_profit', m('netProfit'), amount),
    ...opt('net_profit_yoy', m('npYoy'), (v) => <Change value={v} digits={1} />),
    ...opt('eps_ttm', m('eps'), (v) => num(v)),
    ...opt('roe', m('roe'), (v) => pct(v, 2, false)),
    ...opt('gp_margin', m('gpMargin'), share),
    ...opt('np_margin', m('npMargin'), share),
    ...opt('debt_to_assets', m('debt'), share),
    ...opt('current_ratio', m('currentRatio'), (v) => num(v)),
    ...opt('cfo_to_np', m('cfo'), (v) => num(v)),
  ]
  return (
    <Panel title={m('financials')} testId="stock-fundamentals" extra={<span className="qa-dim qa-small">{m('financialNote', { date: p.as_of })}</span>}>
      <KpiRow>
        <KpiCard label={m('revenue')} value={amount(last.revenue)} foot={<Change value={last.revenue_yoy} digits={1} />} />
        <KpiCard label={m('netProfit')} value={amount(last.net_profit)} foot={<Change value={last.net_profit_yoy} digits={1} />} />
        <KpiCard label={m('roe')} value={pct(last.roe, 2, false)} foot={last.report_period} />
        <KpiCard label={m('debt')} value={share(last.debt_to_assets)} />
      </KpiRow>
      <Table<Fundamental> className="qa-table qa-mt12" size="small" rowKey="report_period" pagination={false} dataSource={rows} columns={cols} scroll={{ x: 1200 }} />
    </Panel>
  )
}

export function FlowPanel({ p }: { p: Profile }) {
  const m = useMkt()
  const flow = p.moneyflow
  const sum = flow.reduce((s, r) => s + (wan(r.main_net_wan) ?? 0), 0)
  let running = 0
  const cumulative = [...flow].reverse().map((r) => ({ date: r.trade_date, value: (running += wan(r.main_net_wan) ?? 0) }))
  return (
    <>
      <Panel title={m('flow')} testId="stock-moneyflow" extra={flow.length > 0 && <span className="qa-small">{m('flowSum', { n: flow.length })} <Flow value={sum} /></span>}>
        {!flow.length ? <Alert type="info" showIcon message={m('noFlow')} /> : (
          <>
            <LineSeries height={160} format={amount} series={[{ key: 'flow', label: m('flowCum'), points: cumulative }]} />
            <Table<FlowRow> className="qa-table qa-mt8" size="small" rowKey="trade_date" dataSource={flow} pagination={{ pageSize: 10, hideOnSinglePage: true }}
              columns={[
                { title: m('dates'), render: (_, r) => r.trade_date },
                { title: m('close'), dataIndex: 'close', align: 'right', render: (v) => num(v) },
                { title: m('changePct'), dataIndex: 'change_pct', align: 'right', render: (v) => <Change value={percentPoints(v)} /> },
                { title: m('turnoverRate'), dataIndex: 'turnover_pct', align: 'right', render: (v) => pct(percentPoints(v), 2, false) },
                { title: m('mainFlow'), dataIndex: 'main_net_wan', align: 'right', render: (v) => <Flow value={wan(v)} /> },
              ]} />
          </>
        )}
      </Panel>
      <Panel title={m('margin')} testId="stock-margin">
        {!p.margin.length ? <Alert type="info" showIcon message={m('noMargin')} /> : (
          <Table<MarginRow> className="qa-table" size="small" rowKey="trade_date" dataSource={p.margin} pagination={{ pageSize: 10, hideOnSinglePage: true }}
            columns={[
              { title: m('dates'), dataIndex: 'trade_date' },
              { title: m('marginBalance'), dataIndex: 'rz_balance', align: 'right', render: amount },
              { title: m('rzBuy'), dataIndex: 'rz_buy', align: 'right', render: amount },
              { title: m('rzNet'), dataIndex: 'rz_net_buy', align: 'right', render: (v) => <Flow value={v} /> },
              { title: m('rqBalance'), dataIndex: 'rq_balance', align: 'right', render: amount },
            ]} />
        )}
      </Panel>
    </>
  )
}

const METRICS: Record<string, [string, (v: number) => string]> = {
  return_1: ['changePct', (v) => pct(v)], return_5: ['ret5', (v) => pct(v)], return_20: ['ret20', (v) => pct(v)],
  turnover: ['turnover', amount], volume_ratio_5: ['volumeRatio', (v) => num(v)], volatility_5: ['volatility', (v) => pct(v, 2, false)],
  rsi_14: ['rsi', (v) => num(v, 1)], pe_ttm: ['pe', (v) => num(v)], pb_mrq: ['pb', (v) => num(v)],
  mcap_yi: ['mcap', (v) => amount(v * 1e8)], roe: ['roe', (v) => pct(v, 2, false)], net_profit_yoy: ['npYoy', (v) => pct(v, 1)],
}

export function providerCode(lakeId?: string | null) {
  if (!lakeId) return ''
  const [, ex, code] = lakeId.split(':')
  return `${code}.${ex}`
}

export function rangeStats(bars: Bar[]) {
  if (bars.length < 2) return { ret: undefined, vol: undefined, dd: undefined }
  const first = bars[0].previous_close || bars[0].open
  const changes = bars.map((b) => b.change).filter((c): c is number => c != null && Number.isFinite(c))
  const mean = changes.reduce((s, c) => s + c, 0) / (changes.length || 1)
  const variance = changes.reduce((s, c) => s + (c - mean) ** 2, 0) / Math.max(1, changes.length - 1)
  let peak = first, dd = 0
  for (const b of bars) {
    peak = Math.max(peak, b.close)
    dd = Math.min(dd, b.close / peak - 1)
  }
  return { ret: bars[bars.length - 1].close / first - 1, vol: Math.sqrt(variance * 252), dd }
}

export function QuantPanel({ p, kline, windowSize }: { p: Profile | undefined; kline: Kline; windowSize: number }) {
  const m = useMkt()
  const { t: tn } = useTranslation('translation')
  const { can } = useFormal()
  const [size, setSize] = useState(windowSize)
  const bars = kline.items.slice(-size)
  const stats = rangeStats(bars)
  const year = kline.items.slice(-250)
  const rows = Object.keys(METRICS).filter((k) => p?.percentiles[k]).map((k) => ({ key: k, ...p!.percentiles[k] }))
  const code = providerCode(p?.instrument.lake_id)
  return (
    <>
      <Panel title={m('rangeStats')} testId="stock-quant-summary"
        extra={<span style={{ display: 'inline-flex', gap: 12 }}>
          <Link to="/quant/factors">{tn('nav.quantFactors')}</Link>
          <Link to="/quant/models">{m('modelsLink')}</Link>
          {code && can('backtests.submit') && <Link to={`/backtests/new?engine=pit_lake&symbols=${code}`}>{m('backtest')}</Link>}
        </span>}>
        <div className="mkt-toolbar">
          <Segmented size="small" value={size} onChange={(v) => setSize(Number(v))}
            options={[[20, '1m'], [60, '3m'], [120, '6m'], [250, '1y'], [750, '3y']].map(([v, k]) => ({ value: v as number, label: m('range.' + k) }))} />
          <span className="qa-dim qa-small">{m('basis.' + kline.price_basis)} · {bars[0]?.trade_date} – {bars[bars.length - 1]?.trade_date}</span>
        </div>
        <KpiRow>
          <KpiCard label={m('rangeReturn')} value={<Change value={stats.ret} />} />
          <KpiCard label={m('annVol')} value={pct(stats.vol, 2, false)} />
          <KpiCard label={m('maxDrawdown')} value={<span className={tone(stats.dd)}>{pct(stats.dd)}</span>} />
          <KpiCard label={m('high52')} value={num(year.length ? Math.max(...year.map((b) => b.high)) : null)} />
          <KpiCard label={m('low52')} value={num(year.length ? Math.min(...year.map((b) => b.low)) : null)} />
          <KpiCard label={m('sessions')} value={bars.length} />
        </KpiRow>
      </Panel>
      {rows.length > 0 && (
        <Panel title={m('percentiles')} testId="stock-percentiles" extra={<span className="qa-dim qa-small">{m('percentileNote', { date: p!.as_of })}</span>}>
          <Table className="qa-table" size="small" rowKey="key" pagination={false} dataSource={rows}
            columns={[
              { title: m('metric'), dataIndex: 'key', width: 180, render: (k: string) => m(METRICS[k][0]) },
              { title: m('value'), width: 140, align: 'right', render: (_, r) => METRICS[r.key][1](r.value) },
              { title: m('rank'), width: 90, align: 'right', render: (_, r) => share(r.percentile) },
              { title: '', render: (_, r) => <div className="mkt-pct"><i style={{ width: `${r.percentile * 100}%` }} /></div> },
            ]} />
        </Panel>
      )}
    </>
  )
}

export function PeersPanel({ p }: { p: Profile }) {
  const m = useMkt()
  const ind = useIndustry()
  if (!p.sector || !p.peers.length) return null
  const s = p.sector
  return (
    <Panel title={m('peers')} testId="stock-peers" flush
      extra={<span className="qa-small">
        <Link to={'/market/quotes?industry=' + encodeURIComponent(s.industry)}>{ind(s.industry)}</Link> <Change value={s.return_1} />
        {s.rank ? <span className="qa-dim"> · {m('sectorRank', { industry: ind(s.industry), rank: s.rank, count: s.count })}</span> : null}
      </span>}>
      <Table<Peer> className="qa-table" size="small" rowKey="lake_id" pagination={false} dataSource={p.peers} showHeader={false}
        columns={[
          { render: (_, r) => <StockLink id={r.instrument_id ?? r.lake_id}>{r.name || r.lake_id.split(':').pop()}</StockLink> },
          { align: 'right', dataIndex: 'close', render: (v) => num(v) },
          { align: 'right', dataIndex: 'return_1', render: (v) => <Change value={v} /> },
          { align: 'right', dataIndex: 'pe_ttm', render: (v) => <span className="qa-dim">PE {num(v, 1)}</span> },
        ]} />
    </Panel>
  )
}
