import { useState, type ReactNode } from 'react'
import { Button, Segmented, Space, Table } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useFormal } from '../../context'
import { Loadable, Panel, useLoad } from '../../kit'
import { useChartColorsFor } from '@/components/price-chart'
import { amount, Change, Flow, num, pct, Sparkline, stockPath, tone, useIndustry, useMkt, wan, type Num } from './market-shared'
import { Link } from 'react-router-dom'

type Leader = {
  instrument_id: string
  lake_id: string
  catalog_id: string | null
  name: string
  industry?: string
  close: Num
  return_1: Num
  return_20?: Num
  turnover?: Num
  main_net_wan?: Num
}
type Sector = {
  industry: string
  count: number
  advancers: number
  decliners: number
  avg_return_1: Num
  avg_return_20: Num
  cap_return_1: Num
  total_turnover: Num
  main_net_wan: Num
  leader: Leader | null
}
type IndexQuote = { code: string; name: string; trade_date: string; close: number; return_1: Num; return_20: Num; spark: number[]; stale: boolean }
export type MarketSummary = {
  as_of: string | null
  indices: IndexQuote[]
  breadth: {
    total_scanned: number; active_count: number; suspended_count: number
    advancers: number; decliners: number; unchanged: number
    gain_over_5pct: number; loss_over_5pct: number; avg_return_1: Num; total_turnover: Num
    limit_up: number; limit_down: number
    distribution: { low: Num; high: Num; count: number }[]
  }
  sectors: Sector[]
  top_gainers: Leader[]
  top_losers: Leader[]
  top_turnover: Leader[]
  moneyflow: { date: string | null; available: boolean; inflow: Leader[]; outflow: Leader[]; net_total_wan: Num }
  margin: { date: string | null; rz_balance: Num; count: number }
}

const sorter = <T,>(key: keyof T) => (a: T, b: T) => ((a[key] as number | null) ?? -Infinity) - ((b[key] as number | null) ?? -Infinity)

function Stat({ label, children }: { label: string; children: ReactNode }) {
  return <div><div className="mkt-stat-label">{label}</div><div className="mkt-stat-value">{children}</div></div>
}

function bucket(b: { low: Num; high: Num }) {
  const f = (v: number) => Math.round(v * 100)
  if (b.low == null) return `<${f(b.high!)}%`
  if (b.high == null) return `>${f(b.low)}%`
  return `${f(b.low)}~${f(b.high)}`
}

export function MarketOverviewPanel({ summary, onIndustry }: {
  summary: ReturnType<typeof useLoad<MarketSummary>>
  onIndustry: (industry: string) => void
}) {
  const m = useMkt()
  const ind = useIndustry()
  const { prefs } = useFormal()
  const colors = useChartColorsFor(prefs.theme, prefs.convention)
  const [board, setBoard] = useState<'gainers' | 'losers' | 'byTurnover' | 'inflow' | 'outflow'>('gainers')
  const [allSectors, setAllSectors] = useState(false)
  const [boards, setBoards] = useState(() => localStorage.getItem('qa.market.boards') !== '0')
  const data = summary.data

  if (!data || summary.error) return <Loadable loading={summary.loading} error={summary.error} reload={summary.reload}>{null}</Loadable>
  if (!data.as_of || !data.breadth) return null

  const b = data.breadth
  const total = Math.max(1, b.advancers + b.decliners + b.unchanged)
  const peak = Math.max(1, ...b.distribution.map((d) => d.count))
  const lists = { gainers: data.top_gainers, losers: data.top_losers, byTurnover: data.top_turnover, inflow: data.moneyflow.inflow, outflow: data.moneyflow.outflow }
  const nameLink = (r: Leader) => <Link className="qa-link" to={stockPath(r.catalog_id ?? r.lake_id)}>{r.name || r.lake_id.split(':').pop()}</Link>
  const hasCap = data.sectors.some((s) => s.cap_return_1 != null)

  const sectorCols: ColumnsType<Sector> = [
    { title: m('industry'), dataIndex: 'industry', render: (v: string) => <button type="button" className="mkt-linkbtn" onClick={() => onIndustry(v)}>{ind(v)}</button> },
    { title: m('changePct'), dataIndex: 'avg_return_1', align: 'right', sorter: sorter<Sector>('avg_return_1'), defaultSortOrder: 'descend', render: (v) => <Change value={v} /> },
    ...(hasCap ? [{ title: m('capWeighted'), dataIndex: 'cap_return_1', align: 'right' as const, sorter: sorter<Sector>('cap_return_1'), render: (v: Num) => <Change value={v} /> }] : []),
    { title: m('ret20'), dataIndex: 'avg_return_20', align: 'right', sorter: sorter<Sector>('avg_return_20'), render: (v) => <Change value={v} /> },
    { title: m('upDown'), align: 'right', render: (_, s) => <span className="qa-tabnum"><span className="up">{s.advancers}</span>/<span className="down">{s.decliners}</span></span> },
    { title: m('turnover'), dataIndex: 'total_turnover', align: 'right', sorter: sorter<Sector>('total_turnover'), render: (v) => amount(v) },
    ...(data.moneyflow.available ? [{ title: m('mainFlow'), dataIndex: 'main_net_wan', align: 'right' as const, sorter: sorter<Sector>('main_net_wan'), render: (v: Num) => <Flow value={wan(v)} /> }] : []),
    { title: m('leader'), render: (_, s) => (s.leader ? <span className="qa-nowrap">{nameLink(s.leader)} <Change value={s.leader.return_1} /></span> : '—') },
  ]
  const flowBoard = board === 'inflow' || board === 'outflow'

  return (
    <div data-testid="market-overview-panel">
      <div className="mkt-indices" aria-label={m('indices')}>
        {data.indices.length === 0 && <div className="qa-dim qa-small">{m('noIndices')}</div>}
        {data.indices.map((ix) => (
          <div key={ix.code} className="mkt-index" data-testid="market-index">
            <span className="mkt-index-name">{ix.name}</span>
            <Sparkline values={ix.spark} color={(ix.return_20 ?? 0) >= 0 ? colors.up : colors.down} />
            <span className={'mkt-index-value ' + tone(ix.return_1)}>{num(ix.close)}</span>
            <span className="qa-small" style={{ gridColumn: '1 / -1' }}>
              <Change value={ix.return_1} /> <span className="qa-dim">· {m('ret20')}</span> <Change value={ix.return_20} />
            </span>
            {ix.stale && <span className="mkt-stale">{m('indexStale', { date: ix.trade_date })}</span>}
          </div>
        ))}
      </div>

      <Panel title={m('breadth')} testId="market-breadth" extra={
        <Space size={8}>
          <span className="qa-dim qa-small">{m('limitHint')}</span>
          <Button size="small" type="link" onClick={() => { localStorage.setItem('qa.market.boards', boards ? '0' : '1'); setBoards(!boards) }}>
            {boards ? m('hideBoards') : m('showBoards')}
          </Button>
        </Space>
      }>
        <div className="qa-flex-between">
          <span className="up">{m('advancers')} {b.advancers}</span>
          <span className="qa-dim">{m('unchanged')} {b.unchanged} · {m('suspended')} {b.suspended_count}</span>
          <span className="down">{m('decliners')} {b.decliners}</span>
        </div>
        <div className="mkt-breadth-bar">
          <span style={{ width: `${(b.advancers / total) * 100}%`, background: colors.up }} />
          <span style={{ width: `${(b.unchanged / total) * 100}%`, background: colors.flat }} />
          <span style={{ width: `${(b.decliners / total) * 100}%`, background: colors.down }} />
        </div>
        <div className="mkt-stats">
          <Stat label={m('totalTurnover')}>{amount(b.total_turnover)}</Stat>
          <Stat label={m('avgReturn')}><Change value={b.avg_return_1} /></Stat>
          <Stat label={m('limitUp')}><span className="up">{b.limit_up}</span></Stat>
          <Stat label={m('limitDown')}><span className="down">{b.limit_down}</span></Stat>
          <Stat label={m('gain5')}><span className="up">{b.gain_over_5pct}</span></Stat>
          <Stat label={m('loss5')}><span className="down">{b.loss_over_5pct}</span></Stat>
          {data.margin.rz_balance ? <Stat label={`${m('marginTotal')} · ${data.margin.date?.slice(5)}`}>{amount(data.margin.rz_balance)}</Stat> : null}
        </div>
        <div className="mkt-dist">
          {b.distribution.map((d, i) => {
            const mid = ((d.low ?? (d.high ?? 0) - 0.02) + (d.high ?? (d.low ?? 0) + 0.02)) / 2
            const color = Math.abs(mid) < 0.005 ? colors.flat : mid > 0 ? colors.up : colors.down
            return (
              <div key={i}>
                <span>{d.count}</span>
                <i style={{ height: `${(d.count / peak) * 60}%`, background: color }} />
                <span className="mkt-dist-label">{bucket(d)}</span>
              </div>
            )
          })}
        </div>
      </Panel>

      {boards && <div className="mkt-split">
        <Panel title={m('sectors')} flush testId="market-sectors"
          extra={data.sectors.length > 8 && (
            <Button size="small" type="link" onClick={() => setAllSectors((v) => !v)}>{allSectors ? m('showLess') : m('showAll')}</Button>
          )}>
          <Table<Sector> className="qa-table" size="small" rowKey="industry" columns={sectorCols} dataSource={data.sectors}
            showSorterTooltip={false} scroll={{ x: 640 }} pagination={allSectors ? false : { pageSize: 8, hideOnSinglePage: true, showSizeChanger: false }} />
        </Panel>
        <Panel title={m('leaders')} testId="market-leaders"
          extra={<span className="qa-dim qa-small">{data.moneyflow.available ? m('flowDate', { date: data.moneyflow.date }) : m('flowUnavailable')}</span>}>
          <Segmented size="small" className="qa-mb8" value={board} onChange={(v) => setBoard(v as typeof board)}
            options={(Object.keys(lists) as (typeof board)[]).map((k) => ({
              value: k, label: m(k), disabled: (k === 'inflow' || k === 'outflow') && !data.moneyflow.available,
            }))} />
          <Table<Leader> className="qa-table" size="small" rowKey="instrument_id" pagination={false} dataSource={lists[board].slice(0, 8)}
            columns={[
              { title: m('name'), render: (_, r) => <span className="qa-nowrap" title={`${r.lake_id.split(':').pop()} · ${ind(r.industry)}`}>{nameLink(r)} <span className="qa-dim qa-small qa-mono">{r.lake_id.split(':').pop()}</span></span> },
              { title: m('close'), dataIndex: 'close', align: 'right', render: (v) => num(v) },
              { title: m('changePct'), dataIndex: 'return_1', align: 'right', render: (v: Num) => <span className={'qa-tabnum ' + tone(v)}>{pct(v)}</span> },
              flowBoard
                ? { title: m('mainFlow'), dataIndex: 'main_net_wan', align: 'right', render: (v: Num) => <Flow value={wan(v)} /> }
                : { title: m('turnover'), dataIndex: 'turnover', align: 'right', render: (v: Num) => amount(v) },
            ]} />
        </Panel>
      </div>}
    </div>
  )
}
